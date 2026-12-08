"""pgvector cosine search over retrievable chunks of one strategy.

Spec: docs/04 Step 5. The WHERE clause matches the partial HNSW index for the strategy.
"""

import numpy as np
from psycopg import Connection

DENSE_SQL = """
SELECT id, 1 - (embedding <=> %(qvec)s) AS score
FROM chunks
WHERE strategy = %(strategy)s AND is_retrievable
ORDER BY embedding <=> %(qvec)s
LIMIT %(k)s
"""


def dense_search(conn: Connection, qvec: list[float], strategy: str, k: int) -> list[tuple[str, float]]:
    """Passage IDs best first, with cosine similarity."""
    rows = conn.execute(DENSE_SQL, {"qvec": np.array(qvec, dtype=np.float32), "strategy": strategy, "k": k})
    return [(r[0], float(r[1])) for r in rows]
