"""Embedded vector store backed by LanceDB (lazy import, zero server).

This is a *derived* store: the vault notes are the source of truth and the
vectors can always be rebuilt from them. Delete propagation therefore
works by rebuilding — :meth:`VectorStore.replace_all` swaps the table
contents for exactly the current note set, and :meth:`VectorStore.prune_to`
removes vectors whose notes no longer exist. ``POST /api/graph/rebuild``
does both, so deleting a note file and rebuilding removes its vectors.

Failure policy: a failed add/upsert NEVER drops the existing table (the
previous implementation did, silently losing every vector). Failures are
logged and raised to the caller, which treats indexing as best-effort.
"""
from __future__ import annotations

import json
import logging
import uuid
from pathlib import Path
from typing import Any, Callable, Iterable

__all__ = ["VectorStore", "VectorStoreUnavailable"]

log = logging.getLogger("healthvault.vector_store")

TABLE = "notes"


class VectorStoreUnavailable(RuntimeError):
    """lancedb is not installed."""


class VectorStore:
    def __init__(
        self,
        db_path: Path | str,
        *,
        connect_fn: Callable[[], Any] | None = None,
    ) -> None:
        self.db_path = Path(db_path)
        # Injectable for tests (fake LanceDB) and alternative embeddings DBs.
        self._connect_fn = connect_fn

    def _connect(self):
        if self._connect_fn is not None:
            return self._connect_fn()
        try:
            import lancedb  # lazy import
        except ImportError as exc:
            raise VectorStoreUnavailable(
                "lancedb is not installed. Install backend/requirements-ai.txt on the Hub."
            ) from exc
        self.db_path.mkdir(parents=True, exist_ok=True)
        return lancedb.connect(str(self.db_path))

    @staticmethod
    def _row(item: dict) -> dict:
        meta = item.get("meta") or {}
        return {
            "id": str(item["id"]),
            "text": str(item.get("text") or ""),
            "vector": [float(x) for x in item["vector"]],
            "meta": json.dumps(meta, default=str),
        }

    @classmethod
    def _rows(cls, items: list[dict]) -> list[dict]:
        """Normalized, id-deduped (last wins), id-sorted rows."""
        by_id: dict[str, dict] = {}
        for item in items or []:
            if item.get("vector"):
                row = cls._row(item)
                by_id[row["id"]] = row
        return [by_id[k] for k in sorted(by_id)]

    @staticmethod
    def _table_names(db: Any) -> set[str]:
        try:
            return set(db.table_names())
        except Exception:
            return set()

    @staticmethod
    def _id_predicate(ids: Iterable[str]) -> str:
        quoted = ", ".join("'" + str(i).replace("'", "''") + "'" for i in ids)
        return f"id IN ({quoted})"

    def _delete_from_table(self, table: Any, ids: list[str]) -> None:
        delete = getattr(table, "delete", None)
        if not callable(delete):
            raise VectorStoreUnavailable("vector table does not support delete")
        for i in range(0, len(ids), 100):
            delete(self._id_predicate(ids[i : i + 100]))

    # --- writes -----------------------------------------------------------
    def add(self, items: list[dict]) -> int:
        """Upsert items ``[{id, text, vector, meta}]`` by note id.

        Re-adding an id replaces its row instead of duplicating it. On
        failure the existing table is kept intact (never dropped) and the
        exception propagates to the best-effort caller.
        """
        rows = self._rows(items)
        if not rows:
            return 0
        db = self._connect()
        if TABLE not in self._table_names(db):
            db.create_table(TABLE, data=rows)
            return len(rows)
        table = db.open_table(TABLE)
        try:
            merge = getattr(table, "merge_insert", None)
            if callable(merge):
                (
                    merge("id")
                    .when_matched_update_all()
                    .when_not_matched_insert_all()
                    .execute(rows)
                )
            else:
                # Older LanceDB: delete-then-add for the same ids.
                try:
                    self._delete_from_table(table, [r["id"] for r in rows])
                except Exception:
                    log.warning("vector delete-before-add unavailable; appending")
                table.add(rows)
        except Exception:
            log.exception(
                "vector upsert failed for %d row(s); existing table kept", len(rows)
            )
            raise
        return len(rows)

    # Backwards-friendly alias: add() is an upsert.
    upsert = add

    def delete(self, ids: Iterable[str]) -> int:
        """Delete vectors by note id. Returns how many ids were targeted."""
        wanted = sorted({str(i) for i in ids or [] if str(i)})
        if not wanted:
            return 0
        db = self._connect()
        if TABLE not in self._table_names(db):
            return 0
        self._delete_from_table(db.open_table(TABLE), wanted)
        return len(wanted)

    def replace_all(self, items: list[dict]) -> int:
        """Deterministically replace the whole table with ``items``.

        Uses a temp-table swap when the backend supports renaming, so a
        failure while building the new table leaves the old one intact.
        An empty item set clears the table (all notes deleted).
        """
        rows = self._rows(items)
        if not rows:
            self.clear()
            return 0
        db = self._connect()
        if TABLE not in self._table_names(db):
            db.create_table(TABLE, data=rows)
            return len(rows)
        rename = getattr(db, "rename_table", None)
        if callable(rename):
            tmp = f"{TABLE}_tmp_{uuid.uuid4().hex[:8]}"
            db.create_table(tmp, data=rows)  # old table untouched if this fails
            try:
                db.drop_table(TABLE)
                rename(tmp, TABLE)
            except Exception:
                log.exception("vector table swap failed; attempting recovery")
                try:
                    if TABLE not in self._table_names(db):
                        db.create_table(TABLE, data=rows)
                finally:
                    try:
                        db.drop_table(tmp)
                    except Exception:
                        pass
                raise
            return len(rows)
        # No rename support: overwrite in place (still no drop-then-fail).
        try:
            db.create_table(TABLE, data=rows, mode="overwrite")
        except TypeError as exc:
            raise VectorStoreUnavailable(
                "vector backend supports neither rename nor overwrite; "
                "existing table kept"
            ) from exc
        return len(rows)

    # --- reads ------------------------------------------------------------
    def ids(self) -> set[str] | None:
        """All note ids currently indexed, or None if they cannot be read."""
        try:
            db = self._connect()
            if TABLE not in self._table_names(db):
                return set()
            table = db.open_table(TABLE)
            if hasattr(table, "to_arrow"):
                return {str(v) for v in table.to_arrow().column("id").to_pylist()}
            if hasattr(table, "to_pandas"):
                return {str(v) for v in table.to_pandas()["id"].tolist()}
        except Exception:
            log.warning("could not list vector ids", exc_info=True)
        return None

    def prune_to(self, keep_ids: Iterable[str]) -> int:
        """Delete vectors whose note id is not in ``keep_ids``.

        Returns the number pruned (0 when the store is unavailable or its
        ids cannot be listed — pruning is best-effort, never destructive
        on uncertainty).
        """
        keep = {str(i) for i in keep_ids or []}
        current = self.ids()
        if current is None:
            return 0
        stale = sorted(current - keep)
        if not stale:
            return 0
        try:
            return self.delete(stale)
        except Exception:
            log.exception("vector prune failed; existing table kept")
            return 0

    def search(self, vector: list[float], limit: int = 5) -> list[dict]:
        try:
            db = self._connect()
            table = db.open_table(TABLE)
        except Exception:
            return []
        try:
            query = table.search([float(x) for x in vector])
            if hasattr(query, "metric"):
                try:
                    query = query.metric("cosine")
                except Exception:
                    pass
            rows = query.limit(max(1, limit)).to_list()
        except Exception:
            return []
        results: list[dict] = []
        for row in rows:
            distance = row.get("_distance")
            if distance is None:
                continue
            score = 1.0 - float(distance)
            try:
                meta = json.loads(row.get("meta") or "{}")
            except (TypeError, ValueError):
                meta = {}
            results.append(
                {
                    "id": str(row.get("id")),
                    "text": row.get("text") or "",
                    "score": score,
                    "meta": meta,
                }
            )
        return results

    def count(self) -> int:
        try:
            db = self._connect()
            return int(db.open_table(TABLE).count_rows())
        except Exception:
            return 0

    def clear(self) -> None:
        try:
            db = self._connect()
        except VectorStoreUnavailable:
            return
        try:
            db.drop_table(TABLE)
        except Exception:
            pass
