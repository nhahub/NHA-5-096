"""Pydantic schemas for Leads list and stats endpoints (P2-4) and manual lead creation (leads-crud)."""

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from pydantic import BaseModel, Field, field_validator

if TYPE_CHECKING:
    from app.models.leads import Lead


class LeadCreateIn(BaseModel):
    """POST /leads: a lead the owner adds by hand. Name and phone are required; blank optional fields count as
    missing."""

    name: str = Field(min_length=1, max_length=300)
    category: str | None = Field(default=None, max_length=200)
    address: str | None = Field(default=None, max_length=500)
    city: str | None = Field(default=None, max_length=120)
    governorate: str | None = Field(default=None, max_length=120)
    website: str | None = Field(default=None, max_length=500)
    phone: str = Field(min_length=1, max_length=40)

    @field_validator("name", "phone")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be blank")
        return value

    @field_validator("category", "address", "city", "governorate", "website")
    @classmethod
    def _blank_is_none(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip() or None


class LeadSummaryOut(BaseModel):
    id: uuid.UUID
    ref_code: str
    source: str
    name: str
    category: str | None = None
    address: str | None = None
    city: str | None = None
    governorate: str | None = None
    website: str | None = None
    rating: float | None = None
    reviews_count: int | None = None
    status: str
    score: int | None = None
    score_reasons: list[str] = Field(default_factory=list)
    disqualify_reason: str | None = None
    sourcing_run_id: uuid.UUID | None = None
    agent_paused: bool = False
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_lead(cls, row: "Lead") -> "LeadSummaryOut":
        return cls(
            id=row.id,
            ref_code=row.ref_code,
            source=row.source,
            name=row.name,
            category=row.category,
            address=row.address,
            city=row.city,
            governorate=row.governorate,
            website=row.website,
            rating=row.rating,
            reviews_count=row.reviews_count,
            status=row.status,
            score=row.score,
            score_reasons=list(row.score_reasons or []),
            disqualify_reason=row.disqualify_reason,
            sourcing_run_id=row.sourcing_run_id,
            agent_paused=row.agent_paused,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )


class LeadListOut(BaseModel):
    items: list[LeadSummaryOut] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    page_size: int = 25


class LeadStatsOut(BaseModel):
    total: int = 0
    by_status: dict[str, int] = Field(default_factory=dict)
    avg_score: float | None = None
    qualified_count: int = 0
    enriched_count: int = 0
    contacted_count: int = 0
    won_count: int = 0
