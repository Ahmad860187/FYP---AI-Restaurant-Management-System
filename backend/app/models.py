"""Core ordering schema (SCRUM-128).

Tenant rule (ADR-0001): every restaurant-owned row carries ``restaurant_id`` and
child rows reference parents through composite ``(restaurant_id, id)`` foreign
keys, so the database itself rejects a reference into another restaurant.

Money is ``NUMERIC(14, 2)`` plus an ISO 4217 code; never a float. LBP rounding
and exchange rates are deliberately not modelled yet.

The Alembic migration in ``alembic/versions`` is the source of truth for the
database; ``tests/test_schema.py`` fails if these models drift from it.
"""

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Identity,
    Index,
    Integer,
    MetaData,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

SUPPORTED_CURRENCIES = ("USD", "LBP")
ORDER_ITEM_STATUSES = ("queued", "preparing", "ready", "served", "cancelled")

_CURRENCY_CHECK = "currency IN ('USD', 'LBP')"
_STATUS_VALUES = ", ".join(f"'{status}'" for status in ORDER_ITEM_STATUSES)

MONEY = Numeric(14, 2, asdecimal=True)


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            # column_0_name (not _N_) keeps composite FK names under PostgreSQL's 63 chars.
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )


def _created_at() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now())


def _restaurant_id() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True))


class Restaurant(Base):
    __tablename__ = "restaurants"

    id: Mapped[uuid.UUID] = _uuid_pk()
    name: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = _created_at()

    __table_args__ = (CheckConstraint("btrim(name) <> ''", name="name_not_blank"),)


class KitchenStation(Base):
    __tablename__ = "kitchen_stations"

    id: Mapped[uuid.UUID] = _uuid_pk()
    restaurant_id: Mapped[uuid.UUID] = _restaurant_id()
    name: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = _created_at()

    __table_args__ = (
        ForeignKeyConstraint(["restaurant_id"], ["restaurants.id"], ondelete="RESTRICT"),
        UniqueConstraint("restaurant_id", "id"),
        UniqueConstraint("restaurant_id", "name"),
        CheckConstraint("btrim(name) <> ''", name="name_not_blank"),
    )


class MenuItem(Base):
    __tablename__ = "menu_items"

    id: Mapped[uuid.UUID] = _uuid_pk()
    restaurant_id: Mapped[uuid.UUID] = _restaurant_id()
    station_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(100))
    is_available: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        ForeignKeyConstraint(["restaurant_id"], ["restaurants.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["restaurant_id", "station_id"],
            ["kitchen_stations.restaurant_id", "kitchen_stations.id"],
            ondelete="RESTRICT",
        ),
        UniqueConstraint("restaurant_id", "id"),
        CheckConstraint("btrim(name) <> ''", name="name_not_blank"),
        CheckConstraint("btrim(category) <> ''", name="category_not_blank"),
    )


class MenuItemPrice(Base):
    """Price history: rows are closed (``valid_to``) rather than updated in place."""

    __tablename__ = "menu_item_prices"

    id: Mapped[uuid.UUID] = _uuid_pk()
    restaurant_id: Mapped[uuid.UUID] = _restaurant_id()
    menu_item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    currency: Mapped[str] = mapped_column(String(3))
    amount: Mapped[Decimal] = mapped_column(MONEY)
    valid_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    valid_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created_at()

    __table_args__ = (
        ForeignKeyConstraint(
            ["restaurant_id", "menu_item_id"],
            ["menu_items.restaurant_id", "menu_items.id"],
            ondelete="RESTRICT",
        ),
        CheckConstraint(_CURRENCY_CHECK, name="currency_supported"),
        CheckConstraint("amount >= 0", name="amount_not_negative"),
        CheckConstraint("valid_to IS NULL OR valid_to > valid_from", name="valid_range"),
        # At most one open (current) price per item and currency.
        Index(
            "uq_menu_item_prices_current",
            "menu_item_id",
            "currency",
            unique=True,
            postgresql_where=text("valid_to IS NULL"),
        ),
    )


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[uuid.UUID] = _uuid_pk()
    restaurant_id: Mapped[uuid.UUID] = _restaurant_id()
    # Client-generated key so a retried (e.g. offline-queued) submission cannot
    # create a duplicate order. Nullable until SCRUM-129 decides if it is required.
    idempotency_key: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    currency: Mapped[str] = mapped_column(String(3))
    created_at: Mapped[datetime] = _created_at()

    __table_args__ = (
        ForeignKeyConstraint(["restaurant_id"], ["restaurants.id"], ondelete="RESTRICT"),
        UniqueConstraint("restaurant_id", "id"),
        # Lets order_items pin their currency to the order's currency.
        UniqueConstraint("restaurant_id", "id", "currency"),
        UniqueConstraint("restaurant_id", "idempotency_key"),
        CheckConstraint(_CURRENCY_CHECK, name="currency_supported"),
    )


class OrderItem(Base):
    """One ordered line, routed to a station.

    Name, price and station are snapshots taken when the order is placed, so
    later menu edits do not rewrite past orders or kitchen tickets.
    """

    __tablename__ = "order_items"

    id: Mapped[uuid.UUID] = _uuid_pk()
    restaurant_id: Mapped[uuid.UUID] = _restaurant_id()
    order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    menu_item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    station_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    item_name: Mapped[str] = mapped_column(String(200))
    quantity: Mapped[int] = mapped_column(Integer)
    unit_price: Mapped[Decimal] = mapped_column(MONEY)
    currency: Mapped[str] = mapped_column(String(3))
    status: Mapped[str] = mapped_column(String(20), server_default=text("'queued'"))
    status_changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    created_at: Mapped[datetime] = _created_at()

    __table_args__ = (
        ForeignKeyConstraint(
            ["restaurant_id", "order_id", "currency"],
            ["orders.restaurant_id", "orders.id", "orders.currency"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["restaurant_id", "menu_item_id"],
            ["menu_items.restaurant_id", "menu_items.id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["restaurant_id", "station_id"],
            ["kitchen_stations.restaurant_id", "kitchen_stations.id"],
            ondelete="RESTRICT",
        ),
        UniqueConstraint("restaurant_id", "id"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("unit_price >= 0", name="unit_price_not_negative"),
        CheckConstraint(_CURRENCY_CHECK, name="currency_supported"),
        CheckConstraint(f"status IN ({_STATUS_VALUES})", name="status_known"),
        # Kitchen screen query: open items for one station.
        Index("ix_order_items_station_queue", "restaurant_id", "station_id", "status"),
        Index("ix_order_items_order_id", "order_id"),
    )


class OrderItemStatusEvent(Base):
    """Append-only status history; ``from_status`` is NULL for the first event."""

    __tablename__ = "order_item_status_events"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    restaurant_id: Mapped[uuid.UUID] = _restaurant_id()
    order_item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    from_status: Mapped[str | None] = mapped_column(String(20))
    to_status: Mapped[str] = mapped_column(String(20))
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        ForeignKeyConstraint(
            ["restaurant_id", "order_item_id"],
            ["order_items.restaurant_id", "order_items.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(
            f"from_status IS NULL OR from_status IN ({_STATUS_VALUES})",
            name="from_status_known",
        ),
        CheckConstraint(f"to_status IN ({_STATUS_VALUES})", name="to_status_known"),
        CheckConstraint("from_status IS NULL OR from_status <> to_status", name="status_changes"),
        Index("ix_order_item_status_events_item_time", "order_item_id", "changed_at"),
    )
