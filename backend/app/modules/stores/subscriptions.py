"""Subscription status (SRS 4.11): active, then a grace period, then expired.

Pure logic with no database access, so every edge case is easy to unit-test.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Protocol


class SubscriptionState(StrEnum):
    ACTIVE = "active"  # inside a paid or trial period
    GRACE = "grace"  # period ended recently; the agent still answers
    EXPIRED = "expired"  # grace period over; the agent is off, the dashboard still works
    NONE = "none"  # no period has started yet


class Period(Protocol):
    plan: str
    starts_at: datetime
    ends_at: datetime


@dataclass(frozen=True)
class SubscriptionStatus:
    state: SubscriptionState
    plan: str | None = None
    # End of continuous coverage: back-to-back periods count as one.
    ends_at: datetime | None = None
    grace_ends_at: datetime | None = None

    @property
    def agent_allowed(self) -> bool:
        return self.state in (SubscriptionState.ACTIVE, SubscriptionState.GRACE)


def subscription_status(
    periods: Iterable[Period], now: datetime, grace: timedelta
) -> SubscriptionStatus:
    covered_until: datetime | None = None
    current_plan: str | None = None  # plan of the period running right now
    last_plan: str | None = None  # plan of the period that ends last
    for period in sorted(periods, key=lambda p: p.starts_at):
        leaves_gap = covered_until is None or period.starts_at > covered_until
        if period.starts_at > now and leaves_gap:
            break  # a future period that doesn't join on to the current coverage
        if covered_until is None or period.ends_at > covered_until:
            covered_until = period.ends_at
            last_plan = period.plan
        if period.starts_at <= now < period.ends_at:
            current_plan = period.plan
    plan = current_plan or last_plan

    if covered_until is None:
        return SubscriptionStatus(SubscriptionState.NONE)
    grace_ends_at = covered_until + grace
    if now < covered_until:
        state = SubscriptionState.ACTIVE
    elif now < grace_ends_at:
        state = SubscriptionState.GRACE
    else:
        state = SubscriptionState.EXPIRED
    return SubscriptionStatus(state, plan, covered_until, grace_ends_at)
