"""BM25 search via ParadeDB pg_search.

Spec: docs/04 Step 6. Uses paradedb.match so punctuation in user questions ("3.4.2?", "(SSRF)")
does not break the query parser. Checked against pg_search 0.27.1.
"""

from psycopg import Connection

BM25_SQL = """
SELECT id, paradedb.score(id) AS score
FROM chunks
WHERE id @@@ paradedb.match('text', %(query)s)
  AND strategy = %(strategy)s AND is_retrievable
ORDER BY score DESC
LIMIT %(k)s
"""


def bm25_search(conn: Connection, query: str, strategy: str, k: int) -> list[tuple[str, float]]:
    """Passage IDs best first, with BM25 score (unbounded; never add it to a cosine score)."""
    if not query.strip():
        return []
    rows = conn.execute(BM25_SQL, {"query": query, "strategy": strategy, "k": k})
    return [(r[0], float(r[1])) for r in rows]
