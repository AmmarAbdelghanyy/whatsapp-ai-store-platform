from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest

from app.modules.stores.models import SubscriptionPlan
from app.modules.stores.subscriptions import (
    SubscriptionState,
    add_months,
    new_period,
    subscription_status,
)

GRACE = timedelta(days=7)
NOW = datetime(2027, 3, 15, 12, 0, tzinfo=UTC)


@dataclass
class Period:
    plan: str
    starts_at: datetime
    ends_at: datetime


def days(n: float) -> datetime:
    return NOW + timedelta(days=n)


def test_no_subscription() -> None:
    status = subscription_status([], NOW, GRACE)
    assert status.state is SubscriptionState.NONE
    assert not status.agent_allowed


def test_active_period() -> None:
    status = subscription_status([Period("trial", days(-3), days(11))], NOW, GRACE)
    assert status.state is SubscriptionState.ACTIVE
    assert status.plan == "trial"
    assert status.ends_at == days(11)
    assert status.grace_ends_at == days(18)
    assert status.agent_allowed


@pytest.mark.parametrize(
    ("ended_days_ago", "expected", "agent_allowed"),
    [
        (0, SubscriptionState.GRACE, True),  # ends exactly now: grace starts
        (6.9, SubscriptionState.GRACE, True),
        (7, SubscriptionState.EXPIRED, False),  # grace period is over
        (30, SubscriptionState.EXPIRED, False),
    ],
)
def test_grace_then_expired(
    ended_days_ago: float, expected: SubscriptionState, agent_allowed: bool
) -> None:
    period = Period("monthly", days(-30 - ended_days_ago), days(-ended_days_ago))
    status = subscription_status([period], NOW, GRACE)
    assert status.state is expected
    assert status.agent_allowed is agent_allowed


def test_back_to_back_periods_count_as_one() -> None:
    periods = [
        Period("monthly", days(-10), days(20)),
        Period("yearly", days(20), days(385)),  # renewal starting when this month ends
    ]
    status = subscription_status(periods, NOW, GRACE)
    assert status.state is SubscriptionState.ACTIVE
    assert status.plan == "monthly"  # the one running now
    assert status.ends_at == days(385)


def test_future_period_after_a_gap_does_not_count_yet() -> None:
    periods = [
        Period("trial", days(-20), days(-10)),
        Period("monthly", days(5), days(35)),
    ]
    status = subscription_status(periods, NOW, GRACE)
    assert status.state is SubscriptionState.EXPIRED
    assert status.ends_at == days(-10)


def test_new_period_after_a_gap_reactivates() -> None:
    periods = [
        Period("trial", days(-60), days(-46)),
        Period("monthly", days(-1), days(29)),
    ]
    status = subscription_status(periods, NOW, GRACE)
    assert status.state is SubscriptionState.ACTIVE
    assert status.plan == "monthly"


def test_only_future_periods() -> None:
    status = subscription_status([Period("monthly", days(1), days(31))], NOW, GRACE)
    assert status.state is SubscriptionState.NONE


@pytest.mark.parametrize(
    ("start", "months", "end"),
    [
        (datetime(2027, 1, 15, 9, 30, tzinfo=UTC), 1, datetime(2027, 2, 15, 9, 30, tzinfo=UTC)),
        (datetime(2027, 1, 31, tzinfo=UTC), 1, datetime(2027, 2, 28, tzinfo=UTC)),
        (datetime(2028, 1, 31, tzinfo=UTC), 1, datetime(2028, 2, 29, tzinfo=UTC)),  # leap year
        (datetime(2027, 12, 10, tzinfo=UTC), 1, datetime(2028, 1, 10, tzinfo=UTC)),
        (datetime(2027, 3, 15, tzinfo=UTC), 12, datetime(2028, 3, 15, tzinfo=UTC)),
        (datetime(2027, 8, 31, tzinfo=UTC), 18, datetime(2029, 2, 28, tzinfo=UTC)),
    ],
)
def test_add_months(start: datetime, months: int, end: datetime) -> None:
    assert add_months(start, months) == end


def status_of(*periods: Period):
    return subscription_status(list(periods), NOW, GRACE)


def test_a_first_period_starts_now() -> None:
    assert new_period(SubscriptionPlan.MONTHLY, current=status_of(), now=NOW) == (
        NOW,
        datetime(2027, 4, 15, 12, 0, tzinfo=UTC),
    )


def test_extending_an_active_subscription_joins_on_to_it() -> None:
    current = status_of(Period("monthly", days(-20), days(10)))
    start, end = new_period(SubscriptionPlan.YEARLY, current=current, now=NOW)
    assert start == days(10)
    assert end == add_months(days(10), 12)


@pytest.mark.parametrize("ended", [-2, -30], ids=["in-grace", "expired"])
def test_after_a_period_ended_the_new_one_starts_now(ended: int) -> None:
    current = status_of(Period("monthly", days(ended - 30), days(ended)))
    start, end = new_period(SubscriptionPlan.MONTHLY, current=current, now=NOW, count=3)
    assert start == NOW
    assert end == add_months(NOW, 3)


def test_a_trial_lasts_a_number_of_days() -> None:
    assert new_period(SubscriptionPlan.TRIAL, current=status_of(), now=NOW, days=14) == (
        NOW,
        days(14),
    )


@pytest.mark.parametrize(
    ("plan", "options"),
    [
        (SubscriptionPlan.TRIAL, {}),
        (SubscriptionPlan.TRIAL, {"days": 0}),
        (SubscriptionPlan.TRIAL, {"days": 14, "count": 2}),
        (SubscriptionPlan.MONTHLY, {"days": 30}),
        (SubscriptionPlan.YEARLY, {"count": 0}),
    ],
)
def test_period_lengths_are_checked(plan: SubscriptionPlan, options: dict) -> None:
    with pytest.raises(ValueError):
        new_period(plan, current=status_of(), now=NOW, **options)
