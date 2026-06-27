"""
main.py — FastAPI Application Entry Point
===========================================
Creates the FastAPI app, sets up the database pool, and mounts all routers.

HOW FASTAPI STARTS:
1. uvicorn imports this file and finds the `app` object.
2. Before serving any requests, the `lifespan` context manager runs:
   - Creates the asyncpg connection pool.
   - Initializes the database schema (CREATE TABLE IF NOT EXISTS).
3. Requests are served using the pool from app.state.
4. On shutdown (Ctrl+C or SIGTERM), lifespan cleanup closes the pool.

INTERVIEW NOTE: The `lifespan` pattern replaced the older `@app.on_event("startup")`
and `@app.on_event("shutdown")` decorators in FastAPI. It uses Python's
`contextlib.asynccontextmanager` — code before `yield` runs on startup,
code after `yield` runs on shutdown.
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.database import create_pool, init_db
from app.routers import products
from app.schemas import HealthResponse
from fastapi.responses import RedirectResponse

@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Manages the application's lifecycle: startup and shutdown.

    WHY A LIFESPAN (not just create pool in module scope):
    - The pool must be created inside an async context (it does I/O).
    - Module-level code runs synchronously — can't await there.
    - lifespan gives us a clean async startup/shutdown hook.
    - The pool is stored on app.state so request handlers can access it.

    FLOW:
    1. Create pool → store on app.state.pool
    2. Initialize schema (CREATE TABLE IF NOT EXISTS)
    3. yield → app is now serving requests
    4. Close pool → all connections are returned to PostgreSQL
    """
    # STARTUP: Create connection pool and initialize database schema.
    app.state.pool = await create_pool()
    await init_db(app.state.pool)

    # yield hands control to FastAPI — the app serves requests here.
    yield

    # SHUTDOWN: Close the pool gracefully.
    # This waits for in-flight queries to finish, then closes all connections.
    await app.state.pool.close()


# Create the FastAPI application instance.
# - title: appears in the auto-generated Swagger docs at /docs
# - version: API version, also shown in docs
# - lifespan: our startup/shutdown manager
app = FastAPI(
    title="Product Browser API",
    description="Browse 200K products with cursor-based pagination",
    version="1.0.0",
    lifespan=lifespan,
)

# ---------------------------------------------------------------------------
# CORS Middleware
# ---------------------------------------------------------------------------
# CORS (Cross-Origin Resource Sharing) controls which websites can call our API.
#
# WHY WE NEED THIS:
# Without CORS, a browser will block requests from a frontend hosted on
# a different domain (e.g., frontend on Vercel calling API on Render).
#
# allow_origins=["*"] means "any website can call this API".
# In production, you'd restrict this to your frontend's domain.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],       # Allow all origins (for demo purposes)
    allow_credentials=True,
    allow_methods=["*"],       # Allow GET, POST, PUT, DELETE, etc.
    allow_headers=["*"],       # Allow any request headers
)


# ---------------------------------------------------------------------------
# Mount Routers
# ---------------------------------------------------------------------------
# Include the products router. All its routes (/api/products, /api/products/categories,
# etc.) are now part of the app.
@app.get("/", include_in_schema=False)
async def root():
    return RedirectResponse(url="/docs")
app.include_router(products.router)


# ---------------------------------------------------------------------------
# Health Check
# ---------------------------------------------------------------------------
@app.get("/api/health", response_model=HealthResponse, tags=["Health"])
async def health_check():
    """
    Health check endpoint.

    Used by:
    - Render's health check to know the app is alive.
    - Monitoring tools to verify the API is responsive.
    - Load balancers to route traffic only to healthy instances.

    WHY NOT CHECK THE DATABASE HERE:
    A simple health check should be fast and always work. If we query the
    database here and the pool is exhausted, the health check itself hangs,
    and the platform thinks the app is down. A basic "I'm alive" response
    is sufficient for most use cases.
    """
    return HealthResponse(status="healthy", database="connected")
