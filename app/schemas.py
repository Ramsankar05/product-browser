"""
schemas.py — Pydantic Models for Request Validation & Response Serialization
=============================================================================
Defines the exact shape of API requests and responses.

WHY PYDANTIC MODELS (not plain dicts):
1. Automatic validation: FastAPI validates query params against these models.
   Invalid input → 422 error with details, before your code even runs.
2. Serialization: Pydantic handles datetime→string, UUID→string, Decimal→string
   conversion automatically when building JSON responses.
3. Documentation: FastAPI generates OpenAPI/Swagger docs from these models.
4. Type safety: Your IDE can catch type errors before runtime.

INTERVIEW NOTE: Pydantic v2 (used here) is rewritten in Rust and is
5-10x faster than Pydantic v1 for validation and serialization.
"""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Response Models
# ---------------------------------------------------------------------------

class ProductResponse(BaseModel):
    """
    A single product in the API response.

    Each field maps directly to a column in the products table.
    Pydantic handles the type conversion:
    - UUID → "550e8400-e29b-41d4-a716-446655440000" (string in JSON)
    - Decimal → "29.99" (string in JSON, preserving exact precision)
    - datetime → "2025-06-25T10:30:00+00:00" (ISO 8601 string in JSON)
    """
    id: UUID
    name: str
    category: str
    price: Decimal
    created_at: datetime
    updated_at: datetime


class PaginationInfo(BaseModel):
    """
    Pagination metadata returned with every list response.

    DESIGN CHOICES:
    - next_cursor is None when there are no more pages.
      The client checks: if next_cursor is not None, show "Load More".
    - has_more is a convenience boolean so the client doesn't have to
      null-check next_cursor.
    - limit echoes back what was used, helpful for debugging.
    """
    next_cursor: str | None = Field(
        None,
        description="Opaque cursor to fetch the next page. None if no more pages.",
    )
    has_more: bool = Field(
        description="True if there are more products after this page.",
    )
    limit: int = Field(
        description="The page size that was used for this request.",
    )


class ProductListResponse(BaseModel):
    """
    The complete response for GET /api/products.

    WHY WRAP IN AN OBJECT (not return a bare list):
    - A bare JSON array `[{...}, {...}]` can't carry pagination metadata.
    - Wrapping in `{"data": [...], "pagination": {...}}` is the standard
      pattern for paginated APIs (used by Stripe, GitHub, Shopify, etc.).
    - It's also extensible: we can add "total_count" or "filters" later
      without breaking existing clients.
    """
    data: list[ProductResponse]
    pagination: PaginationInfo


class CategoriesResponse(BaseModel):
    """Response for GET /api/products/categories."""
    categories: list[str]


class HealthResponse(BaseModel):
    """Response for GET /api/health."""
    status: str
    database: str
