"""Chapter 8, Topic 68: fixed-size chunks against one-control-per-chunk.

Offline (local embedding model), but needs the pgvector container and
DATABASE_URL (deploy/pgvector/README.md). The first run downloads the
embedding model once.
Run: python -m demos.ch8.d01_chunking

Ingests kb/sources twice, into two demo tables: once cut every 800
characters, once with reviewer/kb/chunk.py's per-control chunks. Then runs
five queries against both and checks whether the top result carries the
control ID a reviewer would need to cite.

Watch for: a fixed chunk often starts mid-article, so even when it holds the
right words it does not say which article they belong to. A per-control
chunk always carries its ID, on every piece.
"""

import sys

from demos.ch1.common import banner, table
from reviewer.kb import chunk, db, ingest, retrieve
from reviewer.tools import REPO_ROOT

SOURCES = REPO_ROOT / "kb" / "sources"
FIXED, CONTROLS = "kb_demo_fixed", "kb_demo_controls"
# query, expected framework, expected control ID, how that ID is written in the source text
QUERIES = [
    ("patient diagnosis written to application logs", "INTERNAL", "LOG-1", "LOG-1"),
    ("the processor acts only on documented instructions from the controller", "GDPR", "Art. 28", "Article 28"),
    ("the breach notification must describe the categories and approximate number of data subjects",
     "GDPR", "Art. 33", "Article 33"),
    ("the impact assessment must contain a systematic description of the processing", "GDPR", "Art. 35",
     "Article 35"),
    ("store backend secrets in a key vault, not in code", "OWASP-ASVS", "V13.3.1", "V13.3.1"),
]


def main() -> int:
    if not db.available():
        print("Needs the pgvector container and DATABASE_URL: see deploy/pgvector/README.md.", file=sys.stderr)
        return 1
    fixed, controls = chunk.fixed_chunks(SOURCES, 800), chunk.chunk_sources(SOURCES)
    banner(f"Ingesting: {len(fixed)} fixed 800-char chunks, {len(controls)} per-control chunks")
    ingest.ingest(fixed, FIXED)
    ingest.ingest(controls, CONTROLS)

    rows, wins = [], {"fixed": 0, "control": 0}
    for query, framework, control_id, marker in QUERIES:
        top_fixed = retrieve.search_controls(query, k=1, table=FIXED)[0]
        top_control = retrieve.search_controls(query, k=1, table=CONTROLS)[0]
        # A fixed chunk "carries" the ID only if its own text happens to contain it
        # (sometimes only as a cross-reference such as "referred to in Article 28").
        fixed_ok = marker in top_fixed["text"]
        control_ok = (top_control["framework"], top_control["id"]) == (framework, control_id)
        wins["fixed"] += fixed_ok
        wins["control"] += control_ok
        rows.append([query[:48], f"{framework} {control_id}", "yes" if fixed_ok else "NO",
                     "yes" if control_ok else "NO", f"{top_control['framework']} {top_control['id']}",
                     repr(top_fixed["text"][:32])])

    banner("Does the top result carry the expected control ID?")
    table(["query", "expected", "fixed 800", "per-control", "per-control top hit", "fixed hit starts"], rows)
    print(f"\n  fixed: {wins['fixed']}/5   per-control: {wins['control']}/5")
    print(f"  Demo tables {FIXED} and {CONTROLS} stay in the database; drop them when done.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
