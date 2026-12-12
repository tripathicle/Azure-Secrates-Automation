"""Data models for the secret expiry tracker."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import List, Optional


@dataclass
class SecretRecord:
    uid: str                 # unique id: source:resource_id:key_id
    source: str              # "application" | "servicePrincipal"
    app_id: str              # Azure AD application (client) id
    resource_id: str         # object id
    app_name: str
    secret_id: str           # keyId
    secret_name: str
    expiry_date: datetime
    owner: str

    @property
    def days_until_expiry(self) -> int:
        now = datetime.now(timezone.utc)
        delta = self.expiry_date - now
        return delta.days

    def is_expired(self) -> bool:
        return self.expiry_date <= datetime.now(timezone.utc)


@dataclass
class ThresholdResult:
    secret: SecretRecord
    threshold: int
    days_remaining: int


def thresholds_to_notify(days_remaining: int, already_notified: List[int],
                        thresholds: List[int]) -> List[int]:
    """Return thresholds that should fire now for the given days_remaining.

    A threshold fires when days_remaining <= threshold and it has not already
    been notified. Sorted ascending (most urgent last is fine; caller decides).
    """
    out = []
    for t in sorted(set(thresholds), reverse=True):
        if days_remaining <= t and t not in (already_notified or []):
            out.append(t)
    # de-duplicate: if multiple fire, keep all (missed-run catch-up)
    return sorted(set(out))