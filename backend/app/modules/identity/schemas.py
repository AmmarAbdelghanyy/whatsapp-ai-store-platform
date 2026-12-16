import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field, StringConstraints

# Emails are stored lowercase, so "Owner@Shop.com" and "owner@shop.com" are one account.
Email = Annotated[EmailStr, AfterValidator(lambda v: v.strip().lower())]
# Length only, no composition rules (NIST SP 800-63B). The upper limit keeps hashing cheap.
NewPassword = Annotated[str, Field(min_length=8, max_length=128)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class RegisterRequest(BaseModel):
    email: Email
    password: NewPassword
    full_name: Name


class LoginRequest(BaseModel):
    email: Email
    password: Annotated[str, Field(min_length=1, max_length=128)]


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    full_name: str
    created_at: datetime


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int = Field(description="Seconds until the access token expires.")


class AuthResponse(TokenResponse):
    user: UserOut


class MeResponse(BaseModel):
    user: UserOut
    store_id: uuid.UUID | None = Field(
        description="The owner's store, or null if they haven't created it yet."
    )
