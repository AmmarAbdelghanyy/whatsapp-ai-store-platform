import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StringConstraints, model_validator

from app.core.fields import InputModel, Money, PatchModel, text
from app.modules.catalog.models import InventoryMovement, Product, ProductVariant

ProductName = Annotated[str, text(150, 1)]
Category = Annotated[str, text(60, 1)]
Description = Annotated[str, text(5000)]
# Keys are lowercase so "Size" and "size" are the same option.
OptionKey = Annotated[
    str, StringConstraints(strip_whitespace=True, to_lower=True, min_length=1, max_length=30)
]
OptionValue = Annotated[str, text(50, 1)]
# {"size": "M", "color": "Black"}. A product with one plain version uses {}.
Options = Annotated[dict[OptionKey, OptionValue], Field(max_length=5)]
AttributeValue = Annotated[str, text(200)] | int | float | bool
# Facts the agent can mention, e.g. {"material": "cotton", "fit": "oversized"}.
Attributes = Annotated[dict[Annotated[str, text(50, 1)], AttributeValue], Field(max_length=20)]
Sku = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=64, pattern=r"^[A-Za-z0-9._/-]+$"
    ),
]
Stock = Annotated[int, Field(ge=0, le=1_000_000)]


# --- Input -------------------------------------------------------------------------


class VariantCreate(InputModel):
    sku: Sku | None = None
    options: Options = Field(default_factory=dict)
    price: Money | None = Field(default=None, description="Leave empty to use the base price.")
    stock_quantity: Stock = 0
    is_active: bool = True


class ProductCreate(InputModel):
    name: ProductName
    description: Description | None = None
    category: Category | None = None
    attributes: Attributes = Field(default_factory=dict)
    base_price: Money
    is_active: bool = True
    variants: Annotated[list[VariantCreate], Field(min_length=1, max_length=100)]

    @model_validator(mode="after")
    def _variants_are_distinct(self) -> "ProductCreate":
        options = [tuple(sorted(v.options.items())) for v in self.variants]
        if len(set(options)) != len(options):
            raise ValueError("Two variants have the same options.")
        skus = [v.sku for v in self.variants if v.sku]
        if len(set(skus)) != len(skus):
            raise ValueError("Two variants have the same SKU.")
        return self


class ProductUpdate(PatchModel):
    not_nullable = frozenset({"name", "attributes", "base_price", "is_active"})

    name: ProductName | None = None
    description: Description | None = None
    category: Category | None = None
    attributes: Attributes | None = None
    base_price: Money | None = None
    is_active: bool | None = None


class VariantUpdate(PatchModel):
    """Stock is changed through the stock endpoint, so every change is recorded."""

    not_nullable = frozenset({"options", "is_active"})

    sku: Sku | None = None
    options: Options | None = None
    price: Money | None = None
    is_active: bool | None = None


class StockChange(InputModel):
    """Either add or remove an amount (`delta`), or set the counted total (`set_to`)."""

    delta: Annotated[int, Field(ge=-1_000_000, le=1_000_000)] | None = Field(
        default=None, description="Units to add (positive) or remove (negative)."
    )
    set_to: Stock | None = Field(default=None, description="The new total after a count.")
    reason: Literal["restock", "adjustment"] | None = Field(
        default=None,
        description="Defaults to restock for additions, adjustment for everything else.",
    )
    note: Annotated[str, text(500)] | None = None

    @model_validator(mode="after")
    def _one_kind_of_change(self) -> "StockChange":
        if (self.delta is None) == (self.set_to is None):
            raise ValueError("Send either delta or set_to.")
        if self.delta == 0:
            raise ValueError("delta can't be 0.")
        if self.reason == "restock" and (self.delta is None or self.delta < 0):
            raise ValueError("A restock must add stock (positive delta).")
        return self

    def movement_reason(self) -> str:
        if self.reason:
            return self.reason
        return "restock" if self.delta is not None and self.delta > 0 else "adjustment"


# --- Output ------------------------------------------------------------------------


class VariantOut(BaseModel):
    id: uuid.UUID
    product_id: uuid.UUID
    sku: str | None
    options: dict[str, str]
    price: Decimal | None
    effective_price: Decimal = Field(description="The variant's price, or the base price.")
    stock_quantity: int
    low_stock: bool = Field(description="Active and at or below the store's low-stock level.")
    is_active: bool
    position: int = Field(description="Display order within the product, in the order added.")
    created_at: datetime
    updated_at: datetime

    @classmethod
    def build(
        cls, variant: ProductVariant, base_price: Decimal, low_stock_threshold: int
    ) -> "VariantOut":
        return cls(
            id=variant.id,
            product_id=variant.product_id,
            sku=variant.sku,
            options=variant.options,
            price=variant.price,
            effective_price=variant.price if variant.price is not None else base_price,
            stock_quantity=variant.stock_quantity,
            low_stock=variant.is_active and variant.stock_quantity <= low_stock_threshold,
            is_active=variant.is_active,
            position=variant.position,
            created_at=variant.created_at,
            updated_at=variant.updated_at,
        )


class ProductOut(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None
    category: str | None
    attributes: dict[str, Any]
    base_price: Decimal
    is_active: bool
    total_stock: int = Field(description="Units in stock across active variants.")
    variants: list[VariantOut]
    created_at: datetime
    updated_at: datetime

    @classmethod
    def build(
        cls, product: Product, variants: list[ProductVariant], low_stock_threshold: int
    ) -> "ProductOut":
        return cls(
            id=product.id,
            name=product.name,
            description=product.description,
            category=product.category,
            attributes=product.attributes,
            base_price=product.base_price,
            is_active=product.is_active,
            total_stock=sum(v.stock_quantity for v in variants if v.is_active),
            variants=[
                VariantOut.build(v, product.base_price, low_stock_threshold) for v in variants
            ],
            created_at=product.created_at,
            updated_at=product.updated_at,
        )


class ProductPage(BaseModel):
    items: list[ProductOut]
    total: int
    limit: int
    offset: int


class MovementOut(BaseModel):
    """One line of a variant's stock history."""

    id: uuid.UUID
    variant_id: uuid.UUID
    delta: int
    reason: str
    actor_type: str
    actor_user_id: uuid.UUID | None
    order_id: uuid.UUID | None
    note: str | None
    created_at: datetime

    @classmethod
    def build(cls, movement: InventoryMovement) -> "MovementOut":
        return cls.model_validate(movement, from_attributes=True)


class StockChangeOut(BaseModel):
    variant: VariantOut
    movement: MovementOut | None = Field(description="Null when the stock didn't change.")
