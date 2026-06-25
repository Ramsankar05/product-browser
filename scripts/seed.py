"""
seed.py — Bulk Product Generator
==================================
Generates 200,000 products and inserts them into PostgreSQL using the
COPY protocol for maximum speed.

PERFORMANCE COMPARISON (200K rows):
┌─────────────────────────────┬──────────────┬────────────────────────────────┐
│ Method                      │ Time         │ Why                            │
├─────────────────────────────┼──────────────┼────────────────────────────────┤
│ Individual INSERTs in loop  │ ~60-120s     │ 200K round-trips + commits     │
│ Batched INSERT (1K per)     │ ~10-20s      │ 200 round-trips + SQL parsing  │
│ executemany (prepared stmt) │ ~8-15s       │ Still row-by-row protocol      │
│ COPY protocol (this script) │ ~2-5s        │ Binary streaming, 1 round-trip │
└─────────────────────────────┴──────────────┴────────────────────────────────┘

HOW COPY WORKS:
PostgreSQL's COPY is a special protocol designed for bulk data loading.
Instead of parsing SQL for each row, it streams raw data directly into
the table's storage. asyncpg's copy_records_to_table() uses the binary
format, which is even faster than text-based COPY.

USAGE:
    python scripts/seed.py

    Requires DATABASE_URL environment variable or .env file.
"""

import asyncio
import os
import random
import sys
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import asyncpg

# ---------------------------------------------------------------------------
# Add the project root to Python's path so we can import app.config.
# This is needed because we're running this script from the scripts/ directory
# but importing from the app/ directory.
# ---------------------------------------------------------------------------
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.config import get_settings

# ---------------------------------------------------------------------------
# Product data generation constants
# ---------------------------------------------------------------------------

# 10 realistic product categories.
# These are chosen to represent a typical e-commerce catalog.
CATEGORIES = [
    "Electronics",
    "Clothing",
    "Home & Kitchen",
    "Books",
    "Sports & Outdoors",
    "Toys & Games",
    "Health & Beauty",
    "Automotive",
    "Garden",
    "Office Supplies",
]

# Adjectives and nouns to generate realistic product names.
# format: f"{adjective} {noun}" → "Premium Wireless Headphones"
ADJECTIVES = [
    "Premium", "Ultra", "Classic", "Modern", "Professional",
    "Compact", "Deluxe", "Essential", "Advanced", "Elite",
    "Portable", "Heavy-Duty", "Lightweight", "Eco-Friendly", "Smart",
    "Ergonomic", "Vintage", "Sleek", "Durable", "Multi-Purpose",
]

# Category-specific nouns make product names more realistic.
# Each category maps to a list of product types you'd find in that category.
NOUNS = {
    "Electronics": [
        "Wireless Headphones", "Bluetooth Speaker", "USB-C Cable", "Laptop Stand",
        "Power Bank", "Webcam", "Keyboard", "Mouse", "Monitor", "Tablet",
    ],
    "Clothing": [
        "T-Shirt", "Hoodie", "Jeans", "Sneakers", "Jacket",
        "Dress Shirt", "Socks Pack", "Belt", "Cap", "Sunglasses",
    ],
    "Home & Kitchen": [
        "Blender", "Coffee Maker", "Cutting Board", "Pan Set", "Storage Container",
        "Knife Set", "Toaster", "Water Bottle", "Dish Rack", "Measuring Cups",
    ],
    "Books": [
        "Programming Guide", "Novel", "Cookbook", "Science Textbook", "Art Book",
        "Self-Help Book", "Biography", "History Book", "Travel Guide", "Poetry Collection",
    ],
    "Sports & Outdoors": [
        "Yoga Mat", "Dumbbell Set", "Running Shoes", "Backpack", "Water Bottle",
        "Resistance Bands", "Tennis Racket", "Football", "Camping Tent", "Bike Lock",
    ],
    "Toys & Games": [
        "Board Game", "Puzzle Set", "Action Figure", "Building Blocks", "Card Game",
        "Remote Control Car", "Doll House", "Science Kit", "Art Set", "Stuffed Animal",
    ],
    "Health & Beauty": [
        "Moisturizer", "Sunscreen", "Shampoo", "Toothbrush", "Face Mask",
        "Hair Dryer", "Lip Balm", "Body Wash", "Nail Kit", "Perfume",
    ],
    "Automotive": [
        "Car Charger", "Phone Mount", "Dash Cam", "Tire Gauge", "Seat Cover",
        "Floor Mats", "Air Freshener", "Tool Kit", "Jump Starter", "Wiper Blades",
    ],
    "Garden": [
        "Plant Pot", "Garden Hose", "Pruning Shears", "Seed Pack", "Watering Can",
        "Solar Lights", "Compost Bin", "Lawn Mower", "Gloves", "Fertilizer",
    ],
    "Office Supplies": [
        "Notebook", "Pen Set", "Desk Organizer", "Stapler", "Sticky Notes",
        "Paper Clips", "Whiteboard", "File Folders", "Tape Dispenser", "Calculator",
    ],
}

# Total number of products to generate.
TOTAL_PRODUCTS = 200_000


def generate_products() -> list[tuple]:
    """
    Generate 200,000 product records in memory.

    Returns a list of tuples, where each tuple is one row:
    (id, name, category, price, created_at, updated_at)

    WHY GENERATE ALL IN MEMORY FIRST:
    - Building a Python list of 200K tuples takes ~0.5 seconds and ~100MB RAM.
    - This is negligible compared to the I/O cost of inserting into PostgreSQL.
    - Having all records ready lets us do a single COPY operation.

    TIMESTAMP DISTRIBUTION:
    - created_at is spread across the last 2 years (730 days).
    - This creates a realistic distribution of timestamps so that
      cursor pagination is tested across varied time ranges.
    - updated_at is set to created_at + random offset (0-24 hours),
      simulating products being updated shortly after creation.
    """
    print(f"Generating {TOTAL_PRODUCTS:,} products in memory...")
    start = time.time()

    records = []
    now = datetime.now(timezone.utc)

    # Time range: products created over the past 2 years.
    two_years_seconds = 2 * 365 * 24 * 3600  # ~63 million seconds

    for i in range(TOTAL_PRODUCTS):
        # Pick a random category.
        category = random.choice(CATEGORIES)

        # Generate a product name: "{Adjective} {Category-specific Noun}"
        adjective = random.choice(ADJECTIVES)
        noun = random.choice(NOUNS[category])
        name = f"{adjective} {noun}"

        # Random price between $4.99 and $999.99, rounded to 2 decimal places.
        # Decimal() ensures exact precision (no floating-point artifacts).
        price = Decimal(str(round(random.uniform(4.99, 999.99), 2)))

        # Spread created_at randomly across the last 2 years.
        # random.randint gives a uniform distribution of creation times.
        seconds_ago = random.randint(0, two_years_seconds)
        created_at = now - timedelta(seconds=seconds_ago)

        # updated_at = created_at + small random offset (0-24 hours).
        # This simulates products being edited shortly after creation.
        update_offset = random.randint(0, 86400)  # 0 to 24 hours
        updated_at = created_at + timedelta(seconds=update_offset)

        records.append((
            uuid4(),       # id: UUIDv4, generated client-side
            name,          # name: "Premium Wireless Headphones"
            category,      # category: "Electronics"
            price,         # price: Decimal("29.99")
            created_at,    # created_at: datetime with timezone
            updated_at,    # updated_at: datetime with timezone
        ))

    elapsed = time.time() - start
    print(f"  Generated in {elapsed:.2f} seconds")
    return records


async def seed_database():
    """
    Connect to PostgreSQL, create the table (if needed), and bulk-insert
    all products using the COPY protocol.

    THE COPY PROTOCOL:
    - asyncpg.copy_records_to_table() uses PostgreSQL's binary COPY.
    - It streams all 200K records in a single network round-trip.
    - The database receives raw binary data — no SQL parsing per row.
    - This is 10-50x faster than individual INSERT statements.

    TRANSACTION NOTE:
    copy_records_to_table runs in a single implicit transaction.
    If it fails partway through, ALL rows are rolled back — you won't
    get a partially-seeded database.
    """
    settings = get_settings()

    print(f"Connecting to database...")
    conn = await asyncpg.connect(dsn=settings.database_url, ssl="require")

    try:
        # Create the table and indexes if they don't exist.
        # This is the same schema as in database.py, duplicated here so the
        # seed script can run independently without starting the FastAPI app.
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS products (
                id         UUID           PRIMARY KEY DEFAULT gen_random_uuid(),
                name       VARCHAR(255)   NOT NULL,
                category   VARCHAR(100)   NOT NULL,
                price      NUMERIC(10,2)  NOT NULL,
                created_at TIMESTAMPTZ    NOT NULL DEFAULT now(),
                updated_at TIMESTAMPTZ    NOT NULL DEFAULT now()
            );
        """)

        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_products_created_id
            ON products (created_at DESC, id DESC);
        """)

        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_products_category_created_id
            ON products (category, created_at DESC, id DESC);
        """)

        # Clear existing data before seeding.
        # TRUNCATE is faster than DELETE — it doesn't scan rows, it just
        # deallocates the table's data pages. RESTART IDENTITY resets any
        # sequences (not applicable here with UUIDs, but good practice).
        count = await conn.fetchval("SELECT COUNT(*) FROM products")
        if count > 0:
            print(f"  Found {count:,} existing products. Truncating...")
            await conn.execute("TRUNCATE TABLE products")

        # Generate all products in memory.
        records = generate_products()

        # BULK INSERT using COPY protocol.
        # copy_records_to_table() arguments:
        # - "products": target table name
        # - records: list of tuples (one tuple per row)
        # - columns: column names in the order matching the tuples
        #
        # Under the hood, asyncpg:
        # 1. Sends COPY products(id, name, ...) FROM STDIN (BINARY)
        # 2. Streams all records in PostgreSQL's binary format
        # 3. PostgreSQL writes directly to the table's pages
        print(f"Inserting {TOTAL_PRODUCTS:,} products via COPY protocol...")
        start = time.time()

        await conn.copy_records_to_table(
            "products",
            records=records,
            columns=["id", "name", "category", "price", "created_at", "updated_at"],
        )

        elapsed = time.time() - start
        print(f"  Inserted in {elapsed:.2f} seconds")

        # Verify the insert count.
        final_count = await conn.fetchval("SELECT COUNT(*) FROM products")
        print(f"\nDone! Total products in database: {final_count:,}")

        # Run ANALYZE to update PostgreSQL's query planner statistics.
        # After a large bulk insert, the planner's cardinality estimates
        # are stale. ANALYZE samples the table and updates statistics so
        # the planner can choose optimal query plans (e.g., index scan
        # vs. sequential scan).
        print("Running ANALYZE to update query planner statistics...")
        await conn.execute("ANALYZE products")
        print("  ANALYZE complete.")

    finally:
        # Always close the connection, even if an error occurred.
        await conn.close()
        print("Database connection closed.")


if __name__ == "__main__":
    # asyncio.run() creates an event loop, runs our async function,
    # and cleans up the loop when done.
    asyncio.run(seed_database())
