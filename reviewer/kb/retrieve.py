"""Chapter 8, Topic 70: search the knowledge base, as a function, a CLI and a harness tool.

    python -m reviewer.kb.retrieve "patient diagnosis written to application logs"
    python -m reviewer.kb.retrieve "encrypt data in transit" --framework HIPAA

search_controls embeds the query locally and asks pgvector for the nearest
chunks by cosine distance (the HNSW index), keeping the best chunk per
control. The harness tool also writes every control it returns into the
run's `retrieved` set: Chapter 8's citation check accepts only controls the
model was actually shown in this run.

Tests install an in-memory backend with set_backend(), as llm.set_client()
does for the model, so they never need a database.
"""

from __future__ import annotations

import argparse
import sys

from psycopg import sql

from reviewer.harness import Tool
from reviewer.kb import db, embed

TABLE = "kb_chunks"
FRAMEWORKS = ["INTERNAL", "GDPR", "HIPAA", "OWASP-ASVS", "SOC2"]
_backend = None


def set_backend(backend) -> None:
    """backend: an object with search(query, framework, k) and known() (see tests/fakes.FakeKB)."""
    global _backend
    _backend = backend


def key(framework: str, control_id: str) -> tuple[str, str]:
    """How a control is compared everywhere: framework upper-case, ID without spaces."""
    return str(framework).strip().upper(), "".join(str(control_id).split()).upper()


def search_controls(query: str, framework: str | None = None, k: int = 5, table: str = TABLE) -> list[dict]:
    if _backend is not None:
        return _backend.search(query, framework, k)
    vector = embed.literal(embed.embed([query])[0])
    where = sql.SQL("WHERE framework = %s") if framework else sql.SQL("")
    query_sql = sql.SQL("""SELECT framework, control_id, title, text, embedding <=> %s::vector AS distance
        FROM {} {} ORDER BY embedding <=> %s::vector LIMIT %s""").format(sql.Identifier(table), where)
    params = [vector] + ([framework.upper()] if framework else []) + [vector, max(k, 1) * 4]
    with db.connect() as conn:
        rows = conn.execute(query_sql, params).fetchall()
    best: dict[tuple, dict] = {}
    for fw, control_id, title, text, distance in rows:  # nearest first: keep each control's best chunk
        best.setdefault((fw, control_id), {"framework": fw, "id": control_id, "title": title,
                                           "text": " ".join(text.split())[:300], "distance": round(distance, 4)})
    return list(best.values())[:k]


def known_controls(table: str = TABLE) -> set[tuple[str, str]]:
    if _backend is not None:
        return {key(*c) for c in _backend.known()}
    with db.connect() as conn:
        rows = conn.execute(sql.SQL("SELECT DISTINCT framework, control_id FROM {}")
                            .format(sql.Identifier(table))).fetchall()
    return {key(fw, cid) for fw, cid in rows}


def format_results(results: list[dict]) -> str:
    if not results:
        return "No matching controls."
    return "\n".join(f"[{r['framework']} {r['id']}] {r['title']} (distance {r['distance']})\n  {r['text']}"
                     for r in results)


def make_search_tool(retrieved: set) -> Tool:
    def run(query: str, framework: str | None = None, k: int = 5) -> str:
        if framework and framework.upper() not in FRAMEWORKS:
            return f"ERROR: unknown framework {framework!r}. Use one of: {', '.join(FRAMEWORKS)}"
        results = search_controls(query, framework, min(int(k), 10))
        retrieved.update(key(r["framework"], r["id"]) for r in results)
        return format_results(results)

    return Tool("search_controls",
                "Search the compliance knowledge base (internal policy, GDPR, HIPAA Security Rule, OWASP "
                "ASVS, SOC 2 IDs) by meaning. Describe the behaviour in the code, e.g. 'patient diagnosis "
                "written to logs'. Returns control IDs, titles and text; cite them in each compliance "
                "finding's controls list exactly as returned.",
                {"type": "object", "properties": {
                    "query": {"type": "string"},
                    "framework": {"type": "string", "enum": FRAMEWORKS,
                                  "description": "Optional: search only this framework"},
                    "k": {"type": "integer", "minimum": 1, "maximum": 10, "default": 5}},
                 "required": ["query"]}, run)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Search the compliance knowledge base.")
    parser.add_argument("query")
    parser.add_argument("--framework", choices=FRAMEWORKS)
    parser.add_argument("-k", type=int, default=5)
    args = parser.parse_args(argv)
    try:
        print(format_results(search_controls(args.query, args.framework, args.k)))
    except db.NoDatabase as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
