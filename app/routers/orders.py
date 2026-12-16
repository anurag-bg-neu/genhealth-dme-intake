from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlmodel import Session, select

from app.db import get_session
from app.errors import FieldValidationError
from app.models import Order, OrderCreate, OrderRead, OrderUpdate, User, derive_status, utcnow
from app.security import get_current_user
from app.validators import IssueCode, validate_fields

router = APIRouter(prefix="/orders", tags=["orders"])


def _get_owned(session: Session, order_id: int, user: User) -> Order:
    """Ownership is part of the query: another user's order is a 404, never a 403."""
    order = session.exec(
        select(Order).where(Order.id == order_id, Order.owner_id == user.id)
    ).first()
    if order is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Order not found")
    return order


@router.post("/upload", status_code=status.HTTP_501_NOT_IMPLEMENTED)
def upload_order(user: User = Depends(get_current_user)) -> None:
    raise HTTPException(status.HTTP_501_NOT_IMPLEMENTED, "PDF upload is not implemented yet")


def _validated(raw: dict) -> dict:
    """Run the field validators on client input. Any invalid value rejects the request.

    A missing value (null or blank) is allowed: the field stays null and the order
    stays `needs_review`.
    """
    values, issues = validate_fields(raw)
    invalid = [i for i in issues if i.code != IssueCode.missing]
    if invalid:
        raise FieldValidationError(invalid)
    return values


@router.post("", response_model=OrderRead, status_code=status.HTTP_201_CREATED)
def create_order(
    body: OrderCreate,
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
) -> Order:
    order = Order(**_validated(body.model_dump()), owner_id=user.id, issues=[])
    order.status = derive_status(order)
    session.add(order)
    session.commit()
    session.refresh(order)
    return order


@router.get("", response_model=list[OrderRead])
def list_orders(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
) -> list[Order]:
    stmt = (
        select(Order)
        .where(Order.owner_id == user.id)
        .order_by(Order.id.desc())
        .offset(offset)
        .limit(limit)
    )
    return list(session.exec(stmt).all())


@router.get("/{order_id}", response_model=OrderRead)
def get_order(
    order_id: int,
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
) -> Order:
    return _get_owned(session, order_id, user)


@router.patch("/{order_id}", response_model=OrderRead)
def update_order(
    order_id: int,
    body: OrderUpdate,
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
) -> Order:
    order = _get_owned(session, order_id, user)
    changes = _validated(body.model_dump(exclude_unset=True))
    for field, value in changes.items():
        setattr(order, field, value)
    # A validated edit replaces the extracted value, so its old issues no longer apply.
    order.issues = [i for i in order.issues if i.get("field") not in changes]
    order.status = derive_status(order)
    order.updated_at = utcnow()
    session.add(order)
    session.commit()
    session.refresh(order)
    return order


@router.delete("/{order_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_order(
    order_id: int,
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
) -> Response:
    order = _get_owned(session, order_id, user)
    session.delete(order)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
