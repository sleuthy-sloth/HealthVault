"""SQLite knowledge graph synced from the Obsidian vault.

This is a *derived* store with replace semantics: every rebuild deletes
nodes (and their edges) whose notes/media no longer exist in the vault,
and prunes/replaces vectors for deleted notes. So the delete path is:
delete the note file from the vault, then ``POST /api/graph/rebuild``.
See ``docs/BACKUP.md``.

Edges:
  explicit  - wikilinks and YAML related_* fields
  temporal  - symptoms within 72h of a medication changelog entry
  semantic  - high cosine-similarity symptom <-> research links (never a diagnosis)
"""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from ..config import Settings
from .vault import (
    MEDIA_DIR,
    MEDS_DIR,
    PROVIDERS_DIR,
    RESEARCH_DIR,
    SYMPTOMS_DIR,
    iter_notes,
    parse_datetime,
    slugify,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS nodes (
    id TEXT PRIMARY KEY,
    type TEXT NOT NULL,
    label TEXT NOT NULL,
    path TEXT,
    body TEXT DEFAULT '',
    meta TEXT DEFAULT '{}',
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS edges (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    target TEXT NOT NULL,
    type TEXT NOT NULL,
    label TEXT DEFAULT '',
    weight REAL DEFAULT 1.0,
    created_at TEXT,
    UNIQUE(source, target, type)
);
CREATE INDEX IF NOT EXISTS idx_edges_source ON edges(source);
CREATE INDEX IF NOT EXISTS idx_edges_target ON edges(target);
"""

WIKILINK_RE = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]")


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
    except sqlite3.Error:
        pass
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.commit()


def _ts() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def _dump_meta(meta: dict) -> str:
    return json.dumps(meta, default=str)


def _node_label(meta: dict, fallback: str) -> str:
    for key in ("raw_description", "name", "title"):
        value = meta.get(key)
        if isinstance(value, str) and value.strip():
            text = re.sub(r"\s+", " ", value).strip()
            return text[:120] + ("…" if len(text) > 120 else "")
    terms = meta.get("clinical_terms")
    if isinstance(terms, list) and terms and isinstance(terms[0], dict) and terms[0].get("term"):
        return str(terms[0]["term"])[:120]
    return fallback[:120]


def _upsert_node(conn: sqlite3.Connection, node: dict) -> None:
    conn.execute(
        """INSERT INTO nodes(id, type, label, path, body, meta, updated_at)
           VALUES(:id, :type, :label, :path, :body, :meta, :updated_at)
           ON CONFLICT(id) DO UPDATE SET
             type=excluded.type, label=excluded.label, path=excluded.path,
             body=excluded.body, meta=excluded.meta, updated_at=excluded.updated_at""",
        node,
    )


def _add_edge(conn: sqlite3.Connection, source: str, target: str, type_: str, label: str = "", weight: float = 1.0) -> None:
    if not source or not target or source == target:
        return
    conn.execute(
        """INSERT OR IGNORE INTO edges(source, target, type, label, weight, created_at)
           VALUES(?, ?, ?, ?, ?, ?)""",
        (source, target, type_, label[:300], float(weight), _ts()),
    )


def _note_node(vault: Path, path: Path, meta: dict, body: str, default_type: str) -> dict:
    rel = str(path.relative_to(vault)).replace("\\", "/")
    type_ = str(meta.get("type") or default_type)
    label = _node_label(meta, path.stem.replace("-", " "))
    node_id = str(meta.get("id") or f"{default_type}:{rel}")
    return {
        "id": node_id,
        "type": type_,
        "label": label,
        "path": rel,
        "body": body[:20000],
        "meta": meta,
        "updated_at": _ts(),
        "aliases": _aliases(node_id, rel, label, meta),
    }


def _aliases(node_id: str, rel: str, label: str, meta: dict) -> set[str]:
    names = {node_id, rel, rel.removesuffix(".md"), Path(rel).stem, label, slugify(label)}
    for key in ("name", "title"):
        value = meta.get(key)
        if isinstance(value, str) and value.strip():
            names.add(value.strip())
            names.add(slugify(value))
    names.add(slugify(Path(rel).stem))
    return {n.strip().lower() for n in names if n and n.strip()}


def _link_candidates(raw: str) -> list[str]:
    raw = raw.strip().strip("[]")
    if "|" in raw:
        raw = raw.split("|", 1)[0]
    raw = raw.split("#", 1)[0].strip()
    if not raw:
        return []
    stem = Path(raw).name.removesuffix(".md")
    out = [raw, raw.removesuffix(".md"), stem, slugify(raw), slugify(stem)]
    return [c.lower() for c in out if c]


def _resolve_link(raw: str, alias_map: dict[str, str]) -> str | None:
    for candidate in _link_candidates(raw):
        if candidate in alias_map:
            return alias_map[candidate]
    return None


def _media_nodes(settings: Settings, vault: Path) -> list[dict]:
    media_root = vault / MEDIA_DIR
    nodes: list[dict] = []
    if not media_root.exists():
        return nodes
    for path in sorted(media_root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in {".jpg", ".jpeg", ".png", ".heic", ".webp", ".bmp", ".gif"}:
            continue
        rel = str(path.relative_to(vault)).replace("\\", "/")
        node_id = f"media_{slugify(rel)}"
        nodes.append(
            {
                "id": node_id,
                "type": "media",
                "label": path.name,
                "path": rel,
                "body": "",
                "meta": {"type": "media", "path": rel},
                "updated_at": _ts(),
                "aliases": _aliases(node_id, rel, path.name, {}) | {rel.lower(), path.name.lower(), slugify(path.stem)},
            }
        )
    return nodes


def _text_for_node(node: dict) -> str:
    meta = node.get("meta") or {}
    parts = [node.get("label", "")]
    if node["type"] == "symptom":
        parts.append(str(meta.get("raw_description") or ""))
        for t in meta.get("clinical_terms") or []:
            if isinstance(t, dict):
                parts.append(str(t.get("term") or ""))
    elif node["type"] == "research":
        parts.extend([str(meta.get("title") or ""), str(meta.get("summary") or ""), str(meta.get("url") or "")])
    return re.sub(r"\s+", " ", " ".join(p for p in parts if p)).strip()


def rebuild_graph(
    settings: Settings,
    *,
    llm: Any | None = None,
    vector_store: Any | None = None,
    threshold: float = 0.60,
    max_semantic: int = 25,
    conn: sqlite3.Connection | None = None,
    why_fn: Callable[[str, str], str] | None = None,
) -> dict:
    """Rebuild the graph from the vault with replace semantics.

    Nodes whose notes no longer exist are deleted along with their edges,
    and (when a vector store is supplied) vectors for deleted
    symptom/research notes are pruned even if the LLM is unavailable.
    Safe to call repeatedly; all graph mutations commit together.
    """
    # Defensive bounds (the API schema enforces these too).
    threshold = min(1.0, max(0.0, float(threshold)))
    max_semantic = min(200, max(0, int(max_semantic)))
    vault = settings.vault
    owns_conn = conn is None
    conn = conn or connect(settings.graph_db)
    init_db(conn)

    nodes: list[dict] = []
    folder_map = {
        SYMPTOMS_DIR: "symptom",
        MEDS_DIR: "medication",
        RESEARCH_DIR: "research",
        PROVIDERS_DIR: "provider",
    }
    for sub, default_type in folder_map.items():
        for path, meta, body in iter_notes(vault, sub):
            nodes.append(_note_node(vault, path, meta, body, default_type))
    nodes.extend(_media_nodes(settings, vault))

    # Alias map (first writer wins; frontmatter ids are stable).
    alias_map: dict[str, str] = {}
    ids = {n["id"] for n in nodes}
    for node in nodes:
        for alias in node["aliases"]:
            alias_map.setdefault(alias, node["id"])
    by_id = {n["id"]: n for n in nodes}

    # Replace semantics: edges are rebuilt from scratch and nodes whose
    # notes were deleted from the vault are removed (not just orphaned).
    existing_ids = {r[0] for r in conn.execute("SELECT id FROM nodes")}
    removed_ids = sorted(existing_ids - ids)
    # Preserve semantic edges so a rebuild while Ollama is down (now
    # frequent via debounced auto-rebuild) does not silently unlink
    # symptom<->research. Restored below if the semantic step is skipped.
    preserved_semantic = conn.execute(
        "SELECT source, target, label, weight FROM edges WHERE type='semantic'"
    ).fetchall()
    conn.execute("DELETE FROM edges")
    for i in range(0, len(removed_ids), 500):
        chunk = removed_ids[i : i + 500]
        placeholders = ",".join("?" * len(chunk))
        conn.execute(f"DELETE FROM nodes WHERE id IN ({placeholders})", chunk)
    for node in nodes:
        _upsert_node(
            conn,
            {
                "id": node["id"],
                "type": node["type"],
                "label": node["label"],
                "path": node["path"],
                "body": node["body"],
                "meta": _dump_meta(node["meta"]),
                "updated_at": node["updated_at"],
            },
        )

    stats = {
        "nodes": len(nodes),
        "explicit": 0,
        "temporal": 0,
        "semantic": 0,
        "removed_nodes": len(removed_ids),
        "vectors_pruned": 0,
    }

    # Delete propagation for vectors, independent of LLM availability:
    # only symptom/research notes are ever indexed.
    if vector_store is not None and hasattr(vector_store, "prune_to"):
        try:
            keep = {n["id"] for n in nodes if n["type"] in ("symptom", "research")}
            stats["vectors_pruned"] = int(vector_store.prune_to(keep) or 0)
        except Exception:
            pass

    def add(source: str, target: str | None, type_: str, label: str, weight: float = 1.0) -> bool:
        if not target or target not in ids or target == source:
            return False
        before = conn.total_changes
        _add_edge(conn, source, target, type_, label, weight)
        return conn.total_changes > before

    # --- Explicit YAML links + body wikilinks ----------------------------
    for node in nodes:
        meta = node["meta"]
        if not isinstance(meta, dict):
            continue
        for key in ("related_meds", "related_research"):
            for raw in meta.get(key) or []:
                target = _resolve_link(str(raw), alias_map)
                if add(node["id"], target, "explicit", f"Related ({key.replace('related_', '')})"):
                    stats["explicit"] += 1
        for raw in meta.get("related_media") or []:
            target = _resolve_link(str(raw), alias_map)
            if add(node["id"], target, "media", "Symptom photo"):
                stats["explicit"] += 1
        for match in WIKILINK_RE.findall(node["body"] or ""):
            target = _resolve_link(match, alias_map)
            if target and target != node["id"]:
                # Skip media handled above to avoid duplicate (type differs, so unique allows it)
                if by_id[target]["type"] == "media":
                    if add(node["id"], target, "media", "Photo"):
                        stats["explicit"] += 1
                elif add(node["id"], target, "explicit", "Linked in note"):
                    stats["explicit"] += 1

    # --- Temporal: symptoms within 72h of a med changelog entry ----------
    med_changes: list[tuple[datetime, str, str]] = []
    for node in nodes:
        if node["type"] != "medication":
            continue
        meta = node["meta"]
        for entry in meta.get("changelog") or []:
            if not isinstance(entry, dict):
                continue
            when = parse_datetime(entry.get("date"))
            if when is None:
                continue
            med_changes.append((when, node["id"], str(entry.get("change") or "medication change")))

    window = timedelta(hours=72)
    for node in nodes:
        if node["type"] != "symptom":
            continue
        when = parse_datetime(node["meta"].get("date"))
        if when is None:
            continue
        for change_when, med_id, change in med_changes:
            # After only: a symptom logged before the change cannot have
            # followed it, and linking it would imply a false sequence.
            if timedelta(0) <= when - change_when <= window:
                label = f"Reported within 72h after medication change on {change_when:%Y-%m-%d} ({change})"
                if add(node["id"], med_id, "temporal", label):
                    stats["temporal"] += 1

    # --- Semantic: symptom <-> research via local embeddings + vectors ---
    semantic_done = False
    if llm is not None and vector_store is not None:
        try:
            semantic_done = _semantic_edges(
                nodes, by_id, add, stats, llm=llm, vector_store=vector_store,
                threshold=threshold, max_semantic=max_semantic, why_fn=why_fn, settings=settings)
        except Exception:
            semantic_done = False
    if not semantic_done:
        for source, target, label, weight in preserved_semantic:
            if add(source, target, "semantic", label, weight=weight or 1.0):
                stats["semantic"] += 1

    conn.commit()
    if owns_conn:
        conn.close()
    return stats


def _semantic_edges(
    nodes: list[dict],
    by_id: dict[str, dict],
    add: Callable[..., bool],
    stats: dict,
    *,
    llm: Any,
    vector_store: Any,
    threshold: float,
    max_semantic: int,
    why_fn: Callable[[str, str], str] | None,
    settings: Settings,
) -> bool:
    symptoms = [n for n in nodes if n["type"] == "symptom"]
    research = [n for n in nodes if n["type"] == "research"]
    if not symptoms or not research:
        return True  # nothing to link; not a failure
    try:
        if hasattr(llm, "available") and not llm.available():
            return False
    except Exception:
        return False

    research_by_id = {n["id"]: n for n in research}
    rows = []
    for node in symptoms + research:
        text = _text_for_node(node)[:1200]
        if not text:
            continue
        if hasattr(llm, "embed_one"):
            vec = llm.embed_one(text)
        else:
            vec = llm.embed([text])[0]
        rows.append({"id": node["id"], "text": text, "vector": vec, "meta": {"type": node["type"]}})

    try:
        # Replace (not append) so vectors for deleted/renamed notes do
        # not linger; fall back to upsert-add for minimal fake stores.
        if hasattr(vector_store, "replace_all"):
            vector_store.replace_all(rows)
        else:
            vector_store.add(rows)
    except Exception:
        pass

    # Collect candidates per symptom, then distribute the global budget
    # round-robin (best edge for every symptom first) so early symptoms
    # cannot starve later ones.
    per_symptom: list[list[tuple[float, str, str]]] = []
    embedded_any = bool(rows)
    for symptom in symptoms:
        candidates: list[tuple[float, str, str]] = []
        text = _text_for_node(symptom)[:1200]
        if text:
            try:
                vec = llm.embed_one(text) if hasattr(llm, "embed_one") else llm.embed([text])[0]
                hits = vector_store.search(vec, limit=6)
            except Exception:
                hits = []
            for hit in hits:
                target = str(hit.get("id"))
                if target not in research_by_id or target == symptom["id"]:
                    continue
                score = float(hit.get("score") or 0.0)
                if score < threshold:
                    continue
                candidates.append((score, target, text))
        candidates.sort(key=lambda c: -c[0])
        per_symptom.append(candidates)
    if not embedded_any and not any(per_symptom):
        return False

    added = 0
    depth = 0
    while added < max_semantic:
        progressed = False
        for symptom, candidates in zip(symptoms, per_symptom):
            if added >= max_semantic:
                break
            if depth >= len(candidates):
                continue
            progressed = True
            score, target, text = candidates[depth]
            research_node = research_by_id[target]
            rtext = _text_for_node(research_node)[:1200]
            label = ""
            fn = why_fn or (getattr(llm, "why_relevant", None) if hasattr(llm, "why_relevant") else None)
            if fn is not None:
                try:
                    label = str(fn(text, rtext) or "").strip()
                except Exception:
                    label = ""
            if not label:
                label = f"Semantically similar (score {score:.2f}) — review saved research"
            if add(symptom["id"], target, "semantic", label, weight=round(score, 3)):
                stats["semantic"] += 1
                added += 1
        if not progressed:
            break
        depth += 1
    return True

def _row_to_node(row: sqlite3.Row) -> dict:
    try:
        meta = json.loads(row["meta"] or "{}")
    except (TypeError, ValueError):
        meta = {}
    return {
        "id": row["id"],
        "type": row["type"],
        "label": row["label"],
        "path": row["path"],
        "body": row["body"],
        "meta": meta,
        "updated_at": row["updated_at"],
    }


def delete_node(conn: sqlite3.Connection, node_id: str) -> bool:
    """Delete one node and all its edges. Returns True if a node existed.

    Prefer deleting the vault note + rebuilding (the vault is the source
    of truth); this helper is for targeted derived-store cleanup. Pair
    with ``VectorStore.delete([node_id])`` to forget its vectors too.
    """
    init_db(conn)
    conn.execute("DELETE FROM edges WHERE source = ? OR target = ?", (node_id, node_id))
    cur = conn.execute("DELETE FROM nodes WHERE id = ?", (node_id,))
    conn.commit()
    return cur.rowcount > 0


def get_graph(conn: sqlite3.Connection) -> dict:
    init_db(conn)
    nodes = [_row_to_node(r) for r in conn.execute("SELECT * FROM nodes ORDER BY type, label")]
    edges = [dict(r) for r in conn.execute("SELECT source, target, type, label, weight FROM edges ORDER BY id")]
    return {"nodes": nodes, "edges": edges}


def get_node_detail(conn: sqlite3.Connection, node_id: str) -> dict | None:
    init_db(conn)
    row = conn.execute("SELECT * FROM nodes WHERE id = ?", (node_id,)).fetchone()
    if row is None:
        return None
    node = _row_to_node(row)
    edges = []
    related = []
    for r in conn.execute(
        """SELECT e.source, e.target, e.type, e.label, e.weight,
                  s.label AS source_label, t.label AS target_label
           FROM edges e
           LEFT JOIN nodes s ON s.id = e.source
           LEFT JOIN nodes t ON t.id = e.target
           WHERE e.source = ? OR e.target = ?""",
        (node_id, node_id),
    ):
        e = dict(r)
        other_id = e["target"] if e["source"] == node_id else e["source"]
        other_label = e["target_label"] if e["source"] == node_id else e["source_label"]
        item = {
            "source": e["source"],
            "target": e["target"],
            "type": e["type"],
            "label": e["label"],
            "weight": e["weight"],
            "neighbor_id": other_id,
            "neighbor_label": other_label,
        }
        edges.append(item)
        related.append(item)
    node["edges"] = edges
    node["related"] = related
    return node
