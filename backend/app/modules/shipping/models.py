from decimal import Decimal

from sqlalchemy import CheckConstraint, UniqueConstraint
from sqlalchemy.orm import Mapped

from app.core.governorates import Governorate
from app.core.orm import Base, StoreScoped, Timestamps, UUIDPrimaryKey, check_in, tenant_table_args


class ShippingZone(UUIDPrimaryKey, StoreScoped, Timestamps, Base):
    """The delivery fee and time for one governorate (SRS 4.6.5).

    Governorates without a zone use the store's `default_shipping_fee`, or get no delivery
    if that is empty. Orders copy the fee, so changing a zone never changes old orders.
    """

    __tablename__ = "shipping_zones"

    governorate: Mapped[str]
    fee: Mapped[Decimal]
    # Estimated delivery time in days, e.g. 2 to 4. Both empty if the owner gives none.
    delivery_days_min: Mapped[int | None]
    delivery_days_max: Mapped[int | None]

    __table_args__ = tenant_table_args(
        UniqueConstraint("store_id", "governorate"),
        check_in("governorate", Governorate, name="governorate_valid"),
        CheckConstraint("fee >= 0", name="fee_non_negative"),
        CheckConstraint(
            "(delivery_days_min IS NULL) = (delivery_days_max IS NULL)",
            name="delivery_days_both_or_neither",
        ),
        CheckConstraint(
            "delivery_days_min >= 0 AND delivery_days_max >= delivery_days_min",
            name="delivery_days_range",
        ),
    )
