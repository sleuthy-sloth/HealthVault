"""Embedded vector store backed by LanceDB (lazy import, zero server)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

__all__ = ["VectorStore", "VectorStoreUnavailable"]

TABLE = "notes"


class VectorStoreUnavailable(RuntimeError):
    """lancedb is not installed."""


class VectorStore:
    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)

    def _connect(self):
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

    def add(self, items: list[dict]) -> int:
        """items: [{id, text, vector, meta}]"""
        rows = [self._row(i) for i in items if i.get("vector")]
        if not rows:
            return 0
        db = self._connect()
        tables = {t for t in db.table_names()} if callable(getattr(db, "table_names", None)) else set(db.table_names())
        if TABLE in tables:
            try:
                db.open_table(TABLE).add(rows)
                return len(rows)
            except Exception:
                try:
                    db.drop_table(TABLE)
                except Exception:
                    pass
        db.create_table(TABLE, data=rows)
        return len(rows)

    def search(self, vector: list[float], limit: int = 5) -> list[dict]:
        db = self._connect()
        try:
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
        db = self._connect()
        try:
            return int(db.open_table(TABLE).count_rows())
        except Exception:
            return 0

    def clear(self) -> None:
        db = self._connect()
        try:
            db.drop_table(TABLE)
        except Exception:
            pass
