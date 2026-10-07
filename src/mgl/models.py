"""Data model for a governed memory record (module M1-M10 shared schema)."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from enum import Enum

from . import clock


class SanitizationAction(str, Enum):
    NONE = "none"
    MASK = "mask"
    SUMMARIZE = "summarize"
    ENCRYPT = "encrypt"
    DELETE = "delete"


@dataclass
class Obligation:
    """A time-bound confidentiality obligation (e.g. an NDA clause)."""

    kind: str  # e.g. "NDA", "MNPI", "contract_term"
    severity: float  # 0..1, how much this obligation raises sensitivity
    expires_at: float | None = None  # unix timestamp, None = never expires

    def active(self, at: float) -> bool:
        return self.expires_at is None or at < self.expires_at

    def to_dict(self) -> dict:
        return {"kind": self.kind, "severity": self.severity, "expires_at": self.expires_at}

    @staticmethod
    def from_dict(d: dict) -> "Obligation":
        return Obligation(kind=d["kind"], severity=d["severity"], expires_at=d.get("expires_at"))


@dataclass
class MemoryRecord:
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    tenant_id: str = "default"
    role: str = "default"
    purpose: str = "default"

    # Content actually persisted (post-sanitization, if any)
    content: str = ""
    base_sensitivity: float = 0.0  # S0(m): initial sensitivity from M1
    obligations: list[Obligation] = field(default_factory=list)

    created_at: float = field(default_factory=clock.now)
    last_accessed_at: float = field(default_factory=clock.now)
    access_count: int = 0

    # Cumulative cross-boundary exposure events: list of (weight, timestamp)
    exposure_events: list[tuple[float, float]] = field(default_factory=list)

    # Latest computed values
    risk_score: float = 0.0
    utility_score: float = 0.0
    action: SanitizationAction = SanitizationAction.NONE

    def to_row(self) -> dict:
        return {
            "id": self.id,
            "tenant_id": self.tenant_id,
            "role": self.role,
            "purpose": self.purpose,
            "content": self.content,
            "base_sensitivity": self.base_sensitivity,
            "obligations": [o.to_dict() for o in self.obligations],
            "created_at": self.created_at,
            "last_accessed_at": self.last_accessed_at,
            "access_count": self.access_count,
            "exposure_events": self.exposure_events,
            "risk_score": self.risk_score,
            "utility_score": self.utility_score,
            "action": self.action.value,
        }

    @staticmethod
    def from_row(row: dict) -> "MemoryRecord":
        return MemoryRecord(
            id=row["id"],
            tenant_id=row["tenant_id"],
            role=row["role"],
            purpose=row["purpose"],
            content=row["content"],
            base_sensitivity=row["base_sensitivity"],
            obligations=[Obligation.from_dict(o) for o in row.get("obligations", [])],
            created_at=row["created_at"],
            last_accessed_at=row["last_accessed_at"],
            access_count=row["access_count"],
            exposure_events=[tuple(e) for e in row.get("exposure_events", [])],
            risk_score=row["risk_score"],
            utility_score=row["utility_score"],
            action=SanitizationAction(row["action"]),
        )
