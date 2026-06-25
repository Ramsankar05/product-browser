"""
database.py — PostgreSQL Connection Pool
==========================================
Manages an asyncpg connection pool that is shared across all requests.

WHY A CONNECTION POOL (not connect-per-request):
- Opening a PostgreSQL connection takes ~50-100ms (TCP handshake, auth, TLS).
- With a pool, connections are opened ONCE and reused for thousands of requests.
- asyncpg's pool hands out pre-established connections in <1ms.
- Pool also limits max connections to avoid overwhelming the database.

WHY asyncpg (not psycopg2 or SQLAlchemy):
- asyncpg is async-native — it works with FastAPI's async request handlers
  without blocking the event loop.
- It's the fastest Python PostgreSQL driver (written in Cython).
- It has built-in support for PostgreSQL's COPY protocol (used in our seed script).

INTERVIEW NOTE: The pool is created in the FastAPI lifespan (main.py) and
stored on app.state. Each request handler gets a connection from the pool
via the get_db() dependency.
"""

import asyncpg
from app.config import get_settings


async def create_pool() -> asyncpg.Pool:
    """
    Create and return a connection pool to PostgreSQL.

    WHAT HAPPENS HERE:
    1. asyncpg.create_pool() opens `min_size` connections immediately.
    2. As load increases, it opens more (up to `max_size`).
    3. Idle connections are kept alive and reused.

    WHY ssl="require":
    - Neon (and most hosted PostgreSQL) requires encrypted connections.
    - Without SSL, the connection will be refused.
    - "require" means: always use SSL, but don't verify the server certificate.
      (For production, you'd use "verify-full" with a CA cert.)
    """
    settings = get_settings()
    pool = await asyncpg.create_pool(
        dsn=settings.database_url,
        min_size=settings.db_min_pool_size,
        max_size=settings.db_max_pool_size,
        # Neon and most cloud PostgreSQL providers require SSL.
        # Setting ssl="require" ensures encrypted connections.
        ssl="require",
    )
    return pool


async def init_db(pool: asyncpg.Pool) -> None:
    """
    Initialize the database schema.

    This runs on app startup. It creates the products table and indexes
    if they don't already exist (idempotent via IF NOT EXISTS).

    WHY DO THIS IN CODE (not a separate migration tool):
    - For this single-table app, a migration tool (like Alembic) is overkill.
    - IF NOT EXISTS makes this safe to run multiple times.
    - The schema lives next to the code that uses it — easy to understand.

    INTERVIEW NOTE: In a production app with multiple tables and schema
    evolution, you'd use Alembic for versioned migrations.
    """
    async with pool.acquire() as conn:
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS products (
                -- UUID primary key: globally unique, no sequence contention.
                -- gen_random_uuid() generates UUIDv4 (random) server-side.
                id         UUID           PRIMARY KEY DEFAULT gen_random_uuid(),

                -- Product name. VARCHAR(255) bounds storage.
                name       VARCHAR(255)   NOT NULL,

                -- Category for filtering. Denormalized (not a FK) for simplicity.
                category   VARCHAR(100)   NOT NULL,

                -- NUMERIC(10,2) = exact decimal. Never use FLOAT for money.
                -- Max value: 99,999,999.99. Precision: always 2 decimal places.
                price      NUMERIC(10,2)  NOT NULL,

                -- TIMESTAMPTZ = timestamp with timezone. Always stores in UTC.
                -- DEFAULT now() = set automatically on INSERT.
                -- IMPORTANT: created_at is IMMUTABLE after insert. This is what
                -- makes cursor-based pagination work — the sort key never changes.
                created_at TIMESTAMPTZ    NOT NULL DEFAULT now(),

                -- Tracks last update time. Updated by application code, not a trigger.
                updated_at TIMESTAMPTZ    NOT NULL DEFAULT now()
            );
        """)

        # INDEX 1: Default browsing — "show all products, newest first"
        #
        # Supports: SELECT * FROM products
        #           WHERE (created_at, id) < ($1, $2)
        #           ORDER BY created_at DESC, id DESC
        #           LIMIT 20;
        #
        # WHY (created_at DESC, id DESC):
        # - created_at DESC: products sorted newest-first (our display order).
        # - id DESC: tiebreaker for products with identical created_at.
        #   Without this, products created in the same millisecond could be
        #   split across pages unpredictably.
        #
        # HOW THE B-TREE WORKS HERE:
        # The index is a sorted structure: [newest created_at → oldest].
        # For cursor pagination, PostgreSQL SEEKS to the cursor position
        # in the index and reads forward for exactly LIMIT rows.
        # No rows are skipped or scanned — this is O(log n + limit).
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_products_created_id
            ON products (created_at DESC, id DESC);
        """)

        # INDEX 2: Category-filtered browsing
        #
        # Supports: SELECT * FROM products
        #           WHERE category = $1
        #             AND (created_at, id) < ($2, $3)
        #           ORDER BY created_at DESC, id DESC
        #           LIMIT 20;
        #
        # WHY category is the LEADING column:
        # - B-tree indexes work left-to-right.
        # - category = 'Electronics' narrows to a SUBSET of the tree first.
        # - Then (created_at DESC, id DESC) handles ordering + cursor within
        #   that subset.
        # - If we put created_at first, PostgreSQL would scan ALL timestamps
        #   and filter by category — much slower.
        #
        # INTERVIEW NOTE: This is a "covering" index for the category filter
        # query. PostgreSQL never needs to touch the main table to check the
        # WHERE clause — it gets everything from the index.
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_products_category_created_id
            ON products (category, created_at DESC, id DESC);
        """)
