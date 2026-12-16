from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest

from app.modules.stores.subscriptions import SubscriptionState, subscription_status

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
