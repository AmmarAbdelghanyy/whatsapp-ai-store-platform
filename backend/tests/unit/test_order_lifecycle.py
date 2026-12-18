"""The order lifecycle constants match SRS 4.6.1 exactly."""

from app.modules.orders.models import (
    CUSTOMER_CANCELLABLE_STATUSES,
    CUSTOMER_MODIFIABLE_STATUSES,
    ORDER_TRANSITIONS,
    STOCK_RESTORING_STATUSES,
    OrderStatus,
)

S = OrderStatus


def test_allowed_transitions_are_exactly_the_srs_ones() -> None:
    allowed = {(old, new) for old, targets in ORDER_TRANSITIONS.items() for new in targets}
    assert allowed == {
        (S.NEW, S.CONFIRMED),
        (S.CONFIRMED, S.SHIPPED),
        (S.SHIPPED, S.DELIVERED),
        (S.NEW, S.CANCELLED),
        (S.NEW, S.REJECTED),
        (S.CONFIRMED, S.CANCELLED),
    }


def test_every_status_is_covered_and_final_ones_lead_nowhere() -> None:
    assert set(ORDER_TRANSITIONS) == set(OrderStatus)
    for final in (S.DELIVERED, S.CANCELLED, S.REJECTED):
        assert ORDER_TRANSITIONS[final] == frozenset()


def test_customers_change_or_cancel_only_new_orders() -> None:
    assert set(CUSTOMER_MODIFIABLE_STATUSES) == {S.NEW}
    assert set(CUSTOMER_CANCELLABLE_STATUSES) == {S.NEW}


def test_cancelling_and_rejecting_restore_stock() -> None:
    assert set(STOCK_RESTORING_STATUSES) == {S.CANCELLED, S.REJECTED}
