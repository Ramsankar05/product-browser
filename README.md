# Product Browser API

A FastAPI backend for browsing 200,000 products with cursor-based pagination that remains consistent under concurrent data changes.

## Tech Stack

| Component | Choice | Why |
|-----------|--------|-----|
| Framework | FastAPI | Async-native, auto-generates OpenAPI docs, built-in validation |
| Database | PostgreSQL | ACID-compliant, excellent index support, row-value comparisons |
| DB Driver | asyncpg | Fastest Python PG driver (Cython), native COPY protocol support |
| Config | pydantic-settings | Type-safe env loading with validation |

## Quick Start

### 1. Prerequisites
- Python 3.11+
- A PostgreSQL database (local or [Neon](https://neon.tech) free tier)

### 2. Setup

```bash
# Clone and enter the project
git clone <repo-url>
cd product-browser

# Create virtual environment
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Configure database
cp .env.example .env
# Edit .env and set your DATABASE_URL
```

### 3. Seed the Database

```bash
python scripts/seed.py
```

This generates 200,000 products using PostgreSQL's COPY protocol (~2-5 seconds).

### 4. Run the Server

```bash
uvicorn app.main:app --reload
```

API available at `http://localhost:8000`. Swagger docs at `http://localhost:8000/docs`.

## API Endpoints

### Browse Products
```
GET /api/products?limit=20&cursor=<opaque_cursor>&category=Electronics
```

### List Categories
```
GET /api/products/categories
```

### Get Single Product
```
GET /api/products/{uuid}
```

### Health Check
```
GET /api/health
```

## Design: Cursor-Based Pagination

### The Problem
With offset pagination (`LIMIT 20 OFFSET 40`), inserting new products shifts all subsequent rows. Users see duplicates or miss products.

### The Solution
Cursor-based (keyset) pagination uses a stable reference point — the `(created_at, id)` of the last item seen. The query fetches items **after** that point:

```sql
WHERE (created_at, id) < ($cursor_created_at, $cursor_id)
ORDER BY created_at DESC, id DESC
LIMIT 20
```

- **New inserts** have newer `created_at` → above the cursor → invisible to next page
- **Updates** change `updated_at` but not `created_at` → position unchanged
- **Performance** is O(log n + limit) via index seek — no skipped rows

### Indexes
```sql
-- Default browsing (newest first)
CREATE INDEX idx_products_created_id ON products (created_at DESC, id DESC);

-- Category-filtered browsing
CREATE INDEX idx_products_category_created_id ON products (category, created_at DESC, id DESC);
```

## Project Structure

```
product-browser/
├── app/
│   ├── main.py           # FastAPI app, lifespan, middleware
│   ├── config.py         # Environment-based settings
│   ├── database.py       # asyncpg pool + schema init
│   ├── schemas.py        # Pydantic request/response models
│   ├── routers/
│   │   └── products.py   # Product endpoints (cursor pagination)
│   └── utils/
│       └── cursor.py     # Cursor encode/decode
├── scripts/
│   └── seed.py           # Bulk seed 200K products
├── requirements.txt
└── .env.example
```

## What I'd Improve With More Time

- **Full-text search** on product names using PostgreSQL's `tsvector`/`tsquery`
- **Rate limiting** to prevent API abuse
- **Caching** categories list (changes rarely, queried often)
- **Database migrations** with Alembic for schema versioning
- **Comprehensive test suite** with pytest + httpx
- **Pagination metadata**: total count via a cached/approximate value (`reltuples`)
