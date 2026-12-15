"""Chapter 8, Topic 75: finding_memory, a small demo table of past findings, tagged by subject.

Teams often add "memory" to a reviewer: past findings embedded so similar
code can be recognised next time. That memory is a store of personal data
like any other, so each row carries the subject tag it was written under and
scripts/erase_subject.py can delete by it. Only the erasure demo writes here.
"""

from __future__ import annotations

from psycopg import sql

from reviewer.kb import db, embed

TABLE = "finding_memory"


def create(conn, dim: int) -> None:
    conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
    conn.execute(sql.SQL("""CREATE TABLE IF NOT EXISTS {} (
        id bigserial PRIMARY KEY, subject_tag text NOT NULL, text text NOT NULL,
        embedding vector({}) NOT NULL)""").format(sql.Identifier(TABLE), sql.Literal(dim)))
    conn.execute(sql.SQL("CREATE INDEX IF NOT EXISTS finding_memory_subject ON {} (subject_tag)")
                 .format(sql.Identifier(TABLE)))


def remember(tag: str, texts: list[str]) -> int:
    with db.connect() as conn:
        create(conn, embed.dimension())
        with conn.cursor() as cur:
            cur.executemany(sql.SQL("INSERT INTO {} (subject_tag, text, embedding) VALUES (%s, %s, %s::vector)")
                            .format(sql.Identifier(TABLE)),
                            [(tag, t, embed.literal(v)) for t, v in zip(texts, embed.embed(texts))])
    return len(texts)


def exists(conn) -> bool:
    return conn.execute("SELECT to_regclass(%s)", (TABLE,)).fetchone()[0] is not None


def count(tag: str) -> int:
    with db.connect() as conn:
        if not exists(conn):
            return 0
        return conn.execute(sql.SQL("SELECT count(*) FROM {} WHERE subject_tag = %s")
                            .format(sql.Identifier(TABLE)), (tag,)).fetchone()[0]


def erase(tag: str) -> int:
    with db.connect() as conn:
        if not exists(conn):
            return 0
        return conn.execute(sql.SQL("DELETE FROM {} WHERE subject_tag = %s").format(sql.Identifier(TABLE)),
                            (tag,)).rowcount
