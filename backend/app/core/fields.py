"""Shared building blocks for API input models."""

from decimal import Decimal
from typing import Annotated, Any, ClassVar

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator


def text(max_length: int, min_length: int = 0) -> StringConstraints:
    """Text with surrounding spaces removed and a length limit."""
    return StringConstraints(strip_whitespace=True, min_length=min_length, max_length=max_length)


# Money: exact decimals with at most 2 places, matching NUMERIC(12, 2) in the database.
Money = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]


class InputModel(BaseModel):
    """Request bodies reject unknown fields, so a typo like "low_stok_threshold" is an error
    instead of being silently ignored."""

    model_config = ConfigDict(extra="forbid")


class PatchModel(InputModel):
    """A partial update: only the fields sent are changed.

    Every field is optional. Fields listed in `not_nullable` may be left out but not set
    to null, because the database column requires a value.
    """

    not_nullable: ClassVar[frozenset[str]] = frozenset()

    @model_validator(mode="after")
    def _reject_nulls(self) -> "PatchModel":
        nulls = sorted(
            f for f in self.model_fields_set if f in self.not_nullable and getattr(self, f) is None
        )
        if nulls:
            raise ValueError(f"These fields can't be null: {', '.join(nulls)}.")
        return self

    def changes(self) -> dict[str, Any]:
        """Only the fields the client sent."""
        return self.model_dump(exclude_unset=True)
