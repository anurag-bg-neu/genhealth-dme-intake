from datetime import UTC, date, datetime
from enum import StrEnum

from pydantic import BaseModel, EmailStr
from pydantic import Field as PydField
from sqlalchemy import JSON, Column
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(UTC)


class OrderStatus(StrEnum):
    complete = "complete"
    needs_review = "needs_review"


ORDER_FIELDS = (
    "patient_first_name",
    "patient_last_name",
    "patient_dob",
    "provider_name",
    "provider_npi",
)


class User(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    email: str = Field(unique=True, index=True)
    password_hash: str
    created_at: datetime = Field(default_factory=utcnow)


class OrderFields(SQLModel):
    patient_first_name: str | None = Field(default=None, max_length=100)
    patient_last_name: str | None = Field(default=None, max_length=100)
    patient_dob: date | None = None
    provider_name: str | None = Field(default=None, max_length=200)
    provider_npi: str | None = Field(default=None, max_length=10)


class Order(OrderFields, table=True):
    id: int | None = Field(default=None, primary_key=True)
    owner_id: int = Field(foreign_key="user.id", index=True)
    status: OrderStatus = OrderStatus.needs_review
    issues: list[dict] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


# --- API schemas (owner_id, status and issues are never client-writable) ---


class OrderInput(BaseModel):
    """Raw client input. `app.validators` checks and normalizes it before it is saved."""

    patient_first_name: str | None = PydField(default=None, max_length=300)
    patient_last_name: str | None = PydField(default=None, max_length=300)
    patient_dob: str | None = PydField(default=None, max_length=50)
    provider_name: str | None = PydField(default=None, max_length=300)
    provider_npi: str | None = PydField(default=None, max_length=50)


class OrderCreate(OrderInput):
    pass


class OrderUpdate(OrderInput):
    pass


class Issue(BaseModel):
    field: str
    code: str
    raw_value: str | None = None
    evidence: str | None = None
    page: int | None = None


class OrderRead(OrderFields):
    id: int
    status: OrderStatus
    issues: list[Issue]
    created_at: datetime
    updated_at: datetime


class UserCreate(BaseModel):
    email: EmailStr
    password: str = PydField(min_length=8, max_length=128)


class UserRead(BaseModel):
    id: int
    email: str


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"  # noqa: S105 - OAuth2 token type, not a secret


def derive_status(order: Order) -> OrderStatus:
    """`complete` only when all 5 fields are present and there are no issues."""
    if order.issues or any(getattr(order, f) is None for f in ORDER_FIELDS):
        return OrderStatus.needs_review
    return OrderStatus.complete
