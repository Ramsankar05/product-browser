"""
products.py — Product API Endpoints
=====================================
Contains all endpoints for browsing products with cursor-based pagination.

THIS IS THE CORE OF THE PROJECT. The cursor-based pagination logic in
list_products() is what makes this backend correct under concurrent mutations.

ENDPOINTS:
- GET /api/products          → Browse products (cursor-paginated, filterable)
- GET /api/products/categories → List all categories
- GET /api/products/{id}     → Get one product by ID
"""

from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request

from app.schemas import (
    CategoriesResponse,
    PaginationInfo,
    ProductListResponse,
    ProductResponse,
)
from app.utils.cursor import decode_cursor, encode_cursor

# APIRouter groups related endpoints together.
# prefix="/api/products" means all routes here start with /api/products.
# tags=["Products"] groups them in the auto-generated Swagger docs.
router = APIRouter(prefix="/api/products", tags=["Products"])


@router.get("", response_model=ProductListResponse)
async def list_products(
    request: Request,
    # Query() defines query parameters with validation.
    # ge=1, le=100 means FastAPI will reject limit=0 or limit=500
    # with a 422 Validation Error — our code never sees invalid values.
    cursor: str | None = Query(
        None,
        description="Opaque cursor from previous response. Omit for first page.",
    ),
    limit: int = Query(
        20,
        ge=1,
        le=100,
        description="Number of products per page (1-100).",
    ),
    category: str | None = Query(
        None,
        description="Filter by exact category name.",
    ),
):
    """
    List products with cursor-based pagination, newest first.

    THE ALGORITHM:
    1. Decode the cursor (if provided) to get the position of the last seen item.
    2. Build a SQL query that fetches items AFTER that position.
    3. Fetch limit+1 rows (the +1 trick tells us if there's a next page).
    4. If we got limit+1 rows → has_more=True, encode last item as next_cursor.
    5. Return the data + pagination metadata.

    WHY THIS IS CORRECT UNDER MUTATIONS:
    - New inserts have created_at > cursor position → they're "above" our window.
    - Updates change updated_at but NOT created_at → position doesn't move.
    - Deletes: if a product is deleted, it simply won't appear. No duplicates.
    """
    # Get the connection pool from app.state (set up in main.py lifespan).
    pool = request.app.state.pool

    # -----------------------------------------------------------------------
    # STEP 1: Decode cursor (if provided)
    # -----------------------------------------------------------------------
    cursor_created_at = None
    cursor_id = None

    if cursor:
        try:
            cursor_created_at, cursor_id = decode_cursor(cursor)
        except ValueError:
            # The cursor is malformed — maybe the client tampered with it
            # or it's from a different API version.
            raise HTTPException(
                status_code=400,
                detail="Invalid cursor. Please start pagination from the beginning.",
            )

    # -----------------------------------------------------------------------
    # STEP 2: Build the SQL query dynamically
    # -----------------------------------------------------------------------
    # We build the query with conditional WHERE clauses based on which
    # filters are active. This avoids having 4 separate queries for
    # every combination of (cursor, category).
    #
    # PARAMETERIZED QUERIES: We use $1, $2, etc. — asyncpg sends these
    # as separate parameters over the PostgreSQL wire protocol. The values
    # are NEVER interpolated into the SQL string. This prevents SQL injection
    # completely, by design.

    # Start with an always-true condition so we can append with AND.
    conditions = []
    params = []
    param_index = 1  # asyncpg uses $1, $2, $3... for parameters

    # Category filter (uses idx_products_category_created_id index)
    if category:
        conditions.append(f"category = ${param_index}")
        params.append(category)
        param_index += 1

    # Cursor condition — the heart of keyset pagination.
    #
    # (created_at, id) < ($X, $Y) means:
    #   "give me products that come AFTER the cursor in our sort order"
    #
    # Since we sort DESC, "after" means "less than".
    # This is a ROW VALUE COMPARISON — PostgreSQL evaluates it as:
    #   created_at < $X OR (created_at = $X AND id < $Y)
    #
    # The composite index (created_at DESC, id DESC) makes this a single
    # index range scan — PostgreSQL seeks to the cursor position and reads
    # forward in the index.
    if cursor_created_at and cursor_id:
        conditions.append(f"(created_at, id) < (${param_index}, ${param_index + 1})")
        params.append(cursor_created_at)
        params.append(cursor_id)
        param_index += 2

    # Build the WHERE clause (empty conditions = no WHERE = fetch from start).
    where_clause = ""
    if conditions:
        where_clause = "WHERE " + " AND ".join(conditions)

    # THE LIMIT + 1 TRICK:
    # We fetch one extra row beyond what the client asked for.
    # If we get limit+1 rows → there IS a next page (has_more=True).
    # If we get ≤ limit rows → this is the last page (has_more=False).
    #
    # WHY NOT COUNT(*):
    # SELECT COUNT(*) FROM products scans the entire table (or index).
    # On 200K rows, that's unnecessary work. Fetching 1 extra row is
    # essentially free — the database was already positioned at that
    # spot in the index.
    fetch_limit = limit + 1

    query = f"""
        SELECT id, name, category, price, created_at, updated_at
        FROM products
        {where_clause}
        ORDER BY created_at DESC, id DESC
        LIMIT ${param_index}
    """
    params.append(fetch_limit)

    # -----------------------------------------------------------------------
    # STEP 3: Execute the query
    # -----------------------------------------------------------------------
    async with pool.acquire() as conn:
        # conn.fetch() returns a list of asyncpg.Record objects.
        # Each Record behaves like a dict: row["name"], row["price"], etc.
        rows = await conn.fetch(query, *params)

    # -----------------------------------------------------------------------
    # STEP 4: Determine pagination state
    # -----------------------------------------------------------------------
    # Did we get the extra row? If yes, there are more pages.
    has_more = len(rows) > limit

    # If we got the extra row, remove it — the client asked for `limit` items.
    if has_more:
        rows = rows[:limit]

    # Build the next_cursor from the LAST item on this page.
    # The next request will use this cursor to fetch the next page.
    next_cursor = None
    if has_more and rows:
        last_row = rows[-1]
        next_cursor = encode_cursor(last_row["created_at"], last_row["id"])

    # -----------------------------------------------------------------------
    # STEP 5: Build and return the response
    # -----------------------------------------------------------------------
    products = [
        ProductResponse(
            id=row["id"],
            name=row["name"],
            category=row["category"],
            price=row["price"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
        for row in rows
    ]

    return ProductListResponse(
        data=products,
        pagination=PaginationInfo(
            next_cursor=next_cursor,
            has_more=has_more,
            limit=limit,
        ),
    )


@router.get("/categories", response_model=CategoriesResponse)
async def list_categories(request: Request):
    """
    List all distinct product categories.

    Uses SELECT DISTINCT which, with our idx_products_category_created_id index,
    can do a "loose index scan" (skip scan) — PostgreSQL reads only the first
    entry for each category value in the B-tree, not all 200K rows.
    """
    pool = request.app.state.pool

    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT DISTINCT category FROM products ORDER BY category"
        )

    # Each row is a Record with one column: row["category"].
    categories = [row["category"] for row in rows]
    return CategoriesResponse(categories=categories)


@router.get("/{product_id}", response_model=ProductResponse)
async def get_product(request: Request, product_id: UUID):
    """
    Get a single product by its UUID.

    FastAPI automatically validates that product_id is a valid UUID.
    If someone requests /api/products/not-a-uuid, they get a 422 error
    before this function even runs.

    The query uses the PRIMARY KEY index — O(log n) lookup on 200K rows.
    """
    pool = request.app.state.pool

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT id, name, category, price, created_at, updated_at FROM products WHERE id = $1",
            product_id,
        )

    if row is None:
        raise HTTPException(status_code=404, detail="Product not found")

    return ProductResponse(
        id=row["id"],
        name=row["name"],
        category=row["category"],
        price=row["price"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )
