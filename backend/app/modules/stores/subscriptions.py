"""Subscription status (SRS 4.12): active, then a grace period, then expired.

Periods are added by the platform operator; there is no billing in the MVP. Pure logic with
no database access, so every edge case is easy to unit-test.
"""

import calendar
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Protocol

from app.modules.stores.models import SubscriptionPlan


class SubscriptionState(StrEnum):
    ACTIVE = "active"  # inside a period the operator activated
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


# How long one monthly or yearly period lasts.
PLAN_MONTHS = {SubscriptionPlan.MONTHLY: 1, SubscriptionPlan.YEARLY: 12}


def add_months(moment: datetime, months: int) -> datetime:
    """The same day and time `months` later. Days that don't exist in the target month
    become its last day: 31 January plus one month is 28 or 29 February."""
    index = moment.month - 1 + months
    year, month = moment.year + index // 12, index % 12 + 1
    day = min(moment.day, calendar.monthrange(year, month)[1])
    return moment.replace(year=year, month=month, day=day)


def new_period(
    plan: SubscriptionPlan,
    *,
    current: SubscriptionStatus,
    now: datetime,
    count: int = 1,
    days: int | None = None,
) -> tuple[datetime, datetime]:
    """Start and end of a period the operator adds.

    While the store is active, the new period joins on to the current one, so no day is
    lost. Otherwise it starts now: days spent in the grace period or expired are not
    charged. Monthly and yearly plans last `count` months or years; a trial lasts `days`.
    """
    if plan == SubscriptionPlan.TRIAL:
        if days is None or days < 1 or count != 1:
            raise ValueError("A trial needs a length in days, and nothing else.")
    elif days is not None or count < 1:
        raise ValueError("Monthly and yearly plans are counted in months or years, not days.")

    start = current.ends_at if current.state == SubscriptionState.ACTIVE else now
    assert start is not None
    if plan == SubscriptionPlan.TRIAL:
        assert days is not None
        return start, start + timedelta(days=days)
    return start, add_months(start, PLAN_MONTHS[plan] * count)
