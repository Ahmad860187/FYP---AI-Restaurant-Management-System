"""Core ordering schema (SCRUM-128), aligned with the merged API contract (docs/api/README.md).

Tenant rule (ADR-0001): every restaurant-owned row carries ``restaurant_id`` and
child rows reference parents through composite ``(restaurant_id, id)`` foreign
keys, so the database itself rejects a reference into another restaurant.

Money is ``NUMERIC(14, 2)`` plus an ISO 4217 code; never a float. Each restaurant
has one menu currency and its orders must use it. LBP rounding and exchange rates
are deliberately not modelled yet.

Orders are financial records: deleting an order, order item or status event is
blocked (``ON DELETE RESTRICT``) until a reviewed void/cancel flow exists (US-071).

Recipes (SCRUM-41): ingredients carry a cost per base unit and allergen labels;
a recipe lists ingredient or sub-recipe components, each with a quantity, a unit
and a yield. Costs are computed on read by ``app.recipes`` (never stored), so a
sub-recipe's cost flows into every dish that uses it.

Modifiers (SCRUM-29): a modifier on a dish records what it adds to or removes from
the dish's recipe, so its cost and allergen effect are computed by ``app.modifiers``.

Discounts (SCRUM-24): a discount on an order always carries one of the restaurant's
configured reasons, picked when it is given. Discounts are append-only, like orders.

Payments (SCRUM-22): a bill is settled by cash or card payments in USD or LBP. A
payment in the other currency stores the LBP-per-USD rate it used. Append-only.

AI questions (SCRUM-65, ADR-0004 Rule 2): one row per owner question to the runtime model,
with its outcome, model calls, tokens and cost, so the server enforces the daily question
limit and the monthly budget. No question text and no staff id are stored.

The Alembic migrations in ``alembic/versions`` are the source of truth for the
database; ``tests/test_schema.py`` fails if these models drift from it.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKeyConstraint,
    Identity,
    Index,
    Integer,
    MetaData,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

SUPPORTED_CURRENCIES = ("USD", "LBP")
# Interface languages (US-049); menu text may be translated into any of them.
MENU_LANGUAGES = ("en", "ar", "fr")
ORDER_CHANNELS = ("dine_in", "takeaway")
# Why the kitchen took a dish off (SCRUM-38). `sold_out` periods are run-outs.
UNAVAILABILITY_REASONS = ("sold_out", "missing_ingredient", "equipment", "other")
# Contract LineStatus. `cancelled` returns only with a reviewed void/cancel flow (US-071).
ORDER_ITEM_STATUSES = ("queued", "preparing", "ready", "served")

# Contract limits (backend/app/schemas/orders.py).
MAX_LINE_QUANTITY = 99
MAX_NOTES_LENGTH = 140
MAX_ALLERGEN_REQUIREMENTS = 14
MAX_LINE_MODIFIERS = 10
MAX_TABLE_LABEL_LENGTH = 20
MAX_ALLERGEN_LABEL_LENGTH = 50

# Recipe units (SCRUM-41). Ingredients are costed per base unit; conversions stay
# within one dimension (app/recipes.py). There is no density, so g and ml never mix.
BASE_UNITS = ("g", "ml", "piece")
RECIPE_UNITS = ("g", "kg", "ml", "l", "piece")
# Modifier effects (SCRUM-29): a modifier adds to or removes from a dish's recipe.
MODIFIER_ACTIONS = ("add", "remove")
# Stock ledger (SCRUM-44): why an ingredient's stock moved. Sales are written by
# app.stock when an order is saved; deliveries and counted adjustments by staff.
STOCK_MOVEMENT_KINDS = ("sale", "delivery", "adjustment")
# Discounts (SCRUM-24): a percentage of the order subtotal or a fixed amount.
DISCOUNT_KINDS = ("percent", "amount")
MAX_DISCOUNT_REASON_LENGTH = 60
# Payments (SCRUM-22). Exchange rates are LBP per 1 USD, the way Lebanese tills quote them.
PAYMENT_METHODS = ("cash", "card")
EXCHANGE_RATE = Numeric(14, 4, asdecimal=True)
# AI questions (SCRUM-65). `pending` while the model is being asked. MAX_AI_MODEL_CALLS
# mirrors app.ai.config.MAX_CALLS; it is repeated so ordering code never imports app.ai.
AI_QUESTION_OUTCOMES = ("pending", "answered", "not_supported", "unavailable")
MAX_AI_MODEL_CALLS = 3
AI_COST_USD = Numeric(12, 6, asdecimal=True)

DEFAULT_TIMEZONE = "Asia/Beirut"
# The business day for display numbers rolls over at 04:00 restaurant-local time.
BUSINESS_DAY_ROLLOVER_HOURS = 4


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(value) for value in values)})"


MONEY = Numeric(14, 2, asdecimal=True)
# Cost of one gram or millilitre is often below a cent, so unit costs keep 6 decimals.
UNIT_COST = Numeric(14, 6, asdecimal=True)
RECIPE_QUANTITY = Numeric(12, 3, asdecimal=True)
# Stock is counted in the ingredient's base unit (g, ml, piece) to a thousandth.
STOCK_QUANTITY = Numeric(14, 3, asdecimal=True)
ALLERGENS = ARRAY(String(MAX_ALLERGEN_LABEL_LENGTH))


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


def _sort_order() -> Mapped[int]:
    return mapped_column(Integer, server_default=text("0"))


def _allergens() -> Mapped[list[str]]:
    return mapped_column(ALLERGENS, server_default=text("'{}'"))


class Restaurant(Base):
    __tablename__ = "restaurants"

    id: Mapped[uuid.UUID] = _uuid_pk()
    name: Mapped[str] = mapped_column(String(200))
    # One menu currency per restaurant (contract decision); orders must use it.
    menu_currency: Mapped[str] = mapped_column(String(3), server_default=text("'USD'"))
    # IANA name; defines the business day for display numbers (see app/order_numbers.py).
    timezone: Mapped[str] = mapped_column(String(64), server_default=text(f"'{DEFAULT_TIMEZONE}'"))
    # An ingredient cost rise above this percentage is reported as a finding (SCRUM-88).
    price_rise_tolerance_percent: Mapped[Decimal] = mapped_column(
        Numeric(5, 2, asdecimal=True), server_default=text("5.00")
    )
    created_at: Mapped[datetime] = _created_at()

    __table_args__ = (
        # Target of orders' (restaurant_id, currency) FK.
        UniqueConstraint("id", "menu_currency"),
        CheckConstraint(
            "price_rise_tolerance_percent >= 0", name="price_rise_tolerance_not_negative"
        ),
        CheckConstraint("btrim(name) <> ''", name="name_not_blank"),
        CheckConstraint(_in("menu_currency", SUPPORTED_CURRENCIES), name="menu_currency_supported"),
        CheckConstraint("btrim(timezone) <> ''", name="timezone_not_blank"),
    )


class PublishedDailyFindings(Base):
    __tablename__ = "published_daily_findings"

    restaurant_id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True)
    business_date: Mapped[date] = mapped_column(Date, primary_key=True)
    report: Mapped[dict[str, Any]] = mapped_column(JSONB)

    __table_args__ = (
        ForeignKeyConstraint(["restaurant_id"], ["restaurants.id"], ondelete="CASCADE"),
    )


class SuggestionDecision(Base):
    __tablename__ = "suggestion_decisions"

    restaurant_id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64), primary_key=True)
    business_date: Mapped[date] = mapped_column(Date)
    decision: Mapped[str] = mapped_column(String(8))
    execution_status: Mapped[str] = mapped_column(String(20))
    price_approval_id: Mapped[uuid.UUID | None] = mapped_column(UUID)
    reason: Mapped[str | None] = mapped_column(String(240))
    proposal: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = _created_at()

    __table_args__ = (
        ForeignKeyConstraint(["restaurant_id"], ["restaurants.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(
            ["price_approval_id"], ["price_change_approvals.id"], ondelete="RESTRICT"
        ),
        UniqueConstraint("price_approval_id"),
        CheckConstraint(
            "(decision = 'approved' AND reason IS NULL AND "
            "((execution_status = 'manual' AND price_approval_id IS NULL) OR "
            "(execution_status = 'applied' AND price_approval_id IS NOT NULL))) OR "
            "(decision = 'declined' AND execution_status = 'not_requested' "
            "AND price_approval_id IS NULL)",
            name="valid_decision",
        ),
    )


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


class MenuCategory(Base):
    __tablename__ = "menu_categories"

    id: Mapped[uuid.UUID] = _uuid_pk()
    restaurant_id: Mapped[uuid.UUID] = _restaurant_id()
    name: Mapped[str] = mapped_column(String(100))
    sort_order: Mapped[int] = _sort_order()
    created_at: Mapped[datetime] = _created_at()

    __table_args__ = (
        ForeignKeyConstraint(["restaurant_id"], ["restaurants.id"], ondelete="RESTRICT"),
        UniqueConstraint("restaurant_id", "id"),
        UniqueConstraint("restaurant_id", "name"),
        CheckConstraint("btrim(name) <> ''", name="name_not_blank"),
        CheckConstraint("sort_order >= 0", name="sort_order_not_negative"),
    )


class MenuItem(Base):
    __tablename__ = "menu_items"

    id: Mapped[uuid.UUID] = _uuid_pk()
    restaurant_id: Mapped[uuid.UUID] = _restaurant_id()
    category_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    station_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    sort_order: Mapped[int] = _sort_order()
    # Restaurant-entered labels (US-019), not verified dietary claims.
    allergens: Mapped[list[str]] = _allergens()
    is_available: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    # Head chef's default preparation time, used while the dish has too little history
    # (SCRUM-145). NULL: not set.
    default_prep_minutes: Mapped[int | None] = mapped_column(SmallInteger)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["restaurant_id", "category_id"],
            ["menu_categories.restaurant_id", "menu_categories.id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["restaurant_id", "station_id"],
            ["kitchen_stations.restaurant_id", "kitchen_stations.id"],
            ondelete="RESTRICT",
        ),
        UniqueConstraint("restaurant_id", "id"),
        CheckConstraint("btrim(name) <> ''", name="name_not_blank"),
        CheckConstraint("sort_order >= 0", name="sort_order_not_negative"),
        CheckConstraint("array_position(allergens, NULL) IS NULL", name="allergens_no_nulls"),
        CheckConstraint(
            "default_prep_minutes IS NULL OR default_prep_minutes BETWEEN 1 AND 240",
            name="default_prep_minutes_range",
        ),
    )


class MenuCategoryTranslation(Base):
    """A category name in another interface language (US-049).

    A missing language shows the original ``menu_categories.name``. Translations
    belong to their category, so deleting the category deletes them.
    """

    __tablename__ = "menu_category_translations"

    restaurant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    category_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    language: Mapped[str] = mapped_column(String(2), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))

    __table_args__ = (
        ForeignKeyConstraint(
            ["restaurant_id", "category_id"],
            ["menu_categories.restaurant_id", "menu_categories.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(_in("language", MENU_LANGUAGES), name="language_supported"),
        CheckConstraint("btrim(name) <> ''", name="name_not_blank"),
    )


class MenuItemTranslation(Base):
    """A dish name and description in another interface language (US-049).

    A missing language, or a missing translated description, shows the original
    ``menu_items`` text, never an empty field. Order lines keep the original name.
    """

    __tablename__ = "menu_item_translations"

    restaurant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    menu_item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    language: Mapped[str] = mapped_column(String(2), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        ForeignKeyConstraint(
            ["restaurant_id", "menu_item_id"],
            ["menu_items.restaurant_id", "menu_items.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(_in("language", MENU_LANGUAGES), name="language_supported"),
        CheckConstraint("btrim(name) <> ''", name="name_not_blank"),
        CheckConstraint(
            "description IS NULL OR btrim(description) <> ''", name="description_not_blank"
        ),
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
        CheckConstraint(_in("currency", SUPPORTED_CURRENCIES), name="currency_supported"),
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


# How long an approved price change is measured, in business days after it (SCRUM-92).
PRICE_MEASURE_DAYS_DEFAULT = 14
PRICE_MEASURE_DAYS_RANGE = (7, 56)


class PriceChangeApproval(Base):
    """A menu price change the owner explicitly approved from a suggestion (SCRUM-92).

    Append-only: it keeps the price before and after, what the system suggested, the
    period the suggestion was made for, who approved and when, and how many business
    days after the change its effect is measured. The price itself is changed through
    ``app.menu_prices.set_price``; ``price_id`` is the price row that approval opened.
    """

    __tablename__ = "price_change_approvals"

    id: Mapped[uuid.UUID] = _uuid_pk()
    restaurant_id: Mapped[uuid.UUID] = _restaurant_id()
    menu_item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    price_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    currency: Mapped[str] = mapped_column(String(3))
    old_price: Mapped[Decimal] = mapped_column(MONEY)
    new_price: Mapped[Decimal] = mapped_column(MONEY)
    suggested_price: Mapped[Decimal] = mapped_column(MONEY)
    # The recipe cost of one dish when approved, frozen so a later ingredient change
    # cannot rewrite a measured result (to 0.000001, as in SCRUM-90).
    cost_per_dish: Mapped[Decimal] = mapped_column(UNIT_COST)
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    measure_days: Mapped[int] = mapped_column(
        SmallInteger, server_default=text(str(PRICE_MEASURE_DAYS_DEFAULT))
    )
    approved_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    approved_at: Mapped[datetime] = _created_at()

    __table_args__ = (
        ForeignKeyConstraint(
            ["restaurant_id", "menu_item_id"],
            ["menu_items.restaurant_id", "menu_items.id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(["price_id"], ["menu_item_prices.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["approved_by"], ["staff_users.id"], ondelete="RESTRICT"),
        UniqueConstraint("price_id"),
        CheckConstraint(_in("currency", SUPPORTED_CURRENCIES), name="currency_supported"),
        CheckConstraint(
            "new_price >= 0 AND suggested_price >= 0 AND cost_per_dish >= 0",
            name="prices_not_negative",
        ),
        CheckConstraint("new_price <> old_price", name="price_changes"),
        CheckConstraint("period_end >= period_start", name="period_ordered"),
        CheckConstraint(
            f"measure_days BETWEEN {PRICE_MEASURE_DAYS_RANGE[0]} AND {PRICE_MEASURE_DAYS_RANGE[1]}",
            name="measure_days_range",
        ),
        Index("ix_price_change_approvals_item", "restaurant_id", "menu_item_id", "approved_at"),
    )


class MenuItemUnavailability(Base):
    """One period during which a dish could not be sold (SCRUM-38, US-009).

    Opened when the kitchen marks the item unavailable (``menu_items.is_available``
    becomes false) and closed when it is restored. Written only by
    ``app.availability`` together with the flag. Run-out periods are the input the
    Prep and Waste Assistant reads; nothing here is inferred by AI.
    """

    __tablename__ = "menu_item_unavailability"

    id: Mapped[uuid.UUID] = _uuid_pk()
    restaurant_id: Mapped[uuid.UUID] = _restaurant_id()
    menu_item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    reason: Mapped[str] = mapped_column(String(30))
    note: Mapped[str | None] = mapped_column(String(MAX_NOTES_LENGTH))
    started_at: Mapped[datetime] = _created_at()
    # NULL when not done by a signed-in staff member (seed, script).
    started_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))

    __table_args__ = (
        ForeignKeyConstraint(
            ["restaurant_id", "menu_item_id"],
            ["menu_items.restaurant_id", "menu_items.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(["started_by"], ["staff_users.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["ended_by"], ["staff_users.id"], ondelete="RESTRICT"),
        CheckConstraint(_in("reason", UNAVAILABILITY_REASONS), name="reason_known"),
        CheckConstraint("note IS NULL OR btrim(note) <> ''", name="note_not_blank"),
        CheckConstraint("ended_at IS NULL OR ended_at >= started_at", name="ends_after_start"),
        CheckConstraint(
            "ended_by IS NULL OR ended_at IS NOT NULL", name="ended_by_only_when_ended"
        ),
        # At most one open period per dish.
        Index(
            "uq_menu_item_unavailability_open",
            "restaurant_id",
            "menu_item_id",
            unique=True,
            postgresql_where=text("ended_at IS NULL"),
        ),
        Index(
            "ix_menu_item_unavailability_item_time", "restaurant_id", "menu_item_id", "started_at"
        ),
    )


class OrderNumberCounter(Base):
    """Last ``display_number`` handed out per restaurant and business day."""

    __tablename__ = "order_number_counters"

    restaurant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    business_date: Mapped[date] = mapped_column(Date, primary_key=True)
    last_number: Mapped[int] = mapped_column(Integer)

    __table_args__ = (
        ForeignKeyConstraint(["restaurant_id"], ["restaurants.id"], ondelete="RESTRICT"),
        CheckConstraint("last_number > 0", name="last_number_positive"),
    )


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[uuid.UUID] = _uuid_pk()
    restaurant_id: Mapped[uuid.UUID] = _restaurant_id()
    # Client-generated per order attempt; a retry with the same key must not duplicate.
    idempotency_key: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    # SHA-256 (hex) of the validated, normalized request, so "same key, different body"
    # can be told apart from a retry (409 idempotency_key_reused).
    request_hash: Mapped[str] = mapped_column(String(64))
    channel: Mapped[str] = mapped_column(String(20))
    table_label: Mapped[str | None] = mapped_column(String(MAX_TABLE_LABEL_LENGTH))
    business_date: Mapped[date] = mapped_column(Date)
    display_number: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3))
    created_at: Mapped[datetime] = _created_at()

    __table_args__ = (
        # Also enforces that the order uses its restaurant's menu currency.
        ForeignKeyConstraint(
            ["restaurant_id", "currency"],
            ["restaurants.id", "restaurants.menu_currency"],
            ondelete="RESTRICT",
        ),
        UniqueConstraint("restaurant_id", "id"),
        # Lets order_items pin their currency to the order's currency.
        UniqueConstraint("restaurant_id", "id", "currency"),
        UniqueConstraint("restaurant_id", "idempotency_key"),
        UniqueConstraint("restaurant_id", "business_date", "display_number"),
        CheckConstraint(_in("currency", SUPPORTED_CURRENCIES), name="currency_supported"),
        CheckConstraint(_in("channel", ORDER_CHANNELS), name="channel_known"),
        # Contract: dine_in requires a table label; takeaway must not carry one.
        CheckConstraint(
            "(channel = 'dine_in' AND table_label IS NOT NULL AND btrim(table_label) <> '')"
            " OR (channel = 'takeaway' AND table_label IS NULL)",
            name="table_label_matches_channel",
        ),
        CheckConstraint("request_hash ~ '^[0-9a-f]{64}$'", name="request_hash_sha256_hex"),
        CheckConstraint("display_number > 0", name="display_number_positive"),
    )


class OrderItem(Base):
    """One ordered line, routed to a station.

    Name, price, station and allergen labels are snapshots taken when the order is
    placed, so later menu edits do not rewrite past orders or kitchen tickets.
    """

    __tablename__ = "order_items"

    id: Mapped[uuid.UUID] = _uuid_pk()
    restaurant_id: Mapped[uuid.UUID] = _restaurant_id()
    order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    menu_item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    station_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    item_name: Mapped[str] = mapped_column(String(200))
    quantity: Mapped[int] = mapped_column(Integer)
    notes: Mapped[str | None] = mapped_column(String(MAX_NOTES_LENGTH))
    allergens: Mapped[list[str]] = _allergens()
    # Allergens the guest stated for this line (SCRUM-39); shown until the line is served.
    allergen_requirements: Mapped[list[str]] = _allergens()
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
            ondelete="RESTRICT",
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
        CheckConstraint(f"quantity BETWEEN 1 AND {MAX_LINE_QUANTITY}", name="quantity_range"),
        CheckConstraint(
            f"notes IS NULL OR char_length(notes) BETWEEN 1 AND {MAX_NOTES_LENGTH}",
            name="notes_length",
        ),
        CheckConstraint("array_position(allergens, NULL) IS NULL", name="allergens_no_nulls"),
        CheckConstraint(
            "array_position(allergen_requirements, NULL) IS NULL",
            name="allergen_requirements_no_nulls",
        ),
        CheckConstraint(
            f"cardinality(allergen_requirements) <= {MAX_ALLERGEN_REQUIREMENTS}",
            name="allergen_requirements_count",
        ),
        CheckConstraint("unit_price >= 0", name="unit_price_not_negative"),
        CheckConstraint(_in("currency", SUPPORTED_CURRENCIES), name="currency_supported"),
        CheckConstraint(_in("status", ORDER_ITEM_STATUSES), name="status_known"),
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
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            f"from_status IS NULL OR {_in('from_status', ORDER_ITEM_STATUSES)}",
            name="from_status_known",
        ),
        CheckConstraint(_in("to_status", ORDER_ITEM_STATUSES), name="to_status_known"),
        CheckConstraint("from_status IS NULL OR from_status <> to_status", name="status_changes"),
        Index("ix_order_item_status_events_item_time", "order_item_id", "changed_at"),
    )


class StaffUser(Base):
    __tablename__ = "staff_users"
    id: Mapped[uuid.UUID] = _uuid_pk()
    login: Mapped[str] = mapped_column(String(100), unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    __table_args__ = (
        CheckConstraint("login = lower(btrim(login)) AND login <> ''", name="login_normalized"),
    )


class StaffRole(Base):
    __tablename__ = "staff_roles"
    id: Mapped[uuid.UUID] = _uuid_pk()
    restaurant_id: Mapped[uuid.UUID] = _restaurant_id()
    name: Mapped[str] = mapped_column(String(80))
    permissions: Mapped[list[str]] = mapped_column(ARRAY(String(50)), server_default=text("'{}'"))
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    __table_args__ = (
        ForeignKeyConstraint(["restaurant_id"], ["restaurants.id"], ondelete="RESTRICT"),
        UniqueConstraint("restaurant_id", "id"),
        UniqueConstraint("restaurant_id", "name"),
        CheckConstraint("btrim(name) <> ''", name="name_not_blank"),
        CheckConstraint("version > 0", name="version_positive"),
        CheckConstraint("array_position(permissions, NULL) IS NULL", name="permissions_no_nulls"),
        CheckConstraint(
            "permissions <@ ARRAY['discounts.apply','orders.void','payments.refund',"
            "'menu.prices.update','reports.read','orders.read','orders.create',"
            "'kitchen.read','kitchen.update','staff.schedule.manage',"
            "'staff.payroll.read','menu.recipes.manage','kitchen.prep_time.manage',"
            "'brief.read']::varchar[]",
            name="permissions_known",
        ),
    )


class StaffMember(Base):
    __tablename__ = "staff_memberships"
    id: Mapped[uuid.UUID] = _uuid_pk()
    restaurant_id: Mapped[uuid.UUID] = _restaurant_id()
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    role_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    is_owner: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    __table_args__ = (
        ForeignKeyConstraint(["restaurant_id"], ["restaurants.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["user_id"], ["staff_users.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["restaurant_id", "role_id"],
            ["staff_roles.restaurant_id", "staff_roles.id"],
            ondelete="RESTRICT",
        ),
        UniqueConstraint("restaurant_id", "user_id"),
        UniqueConstraint("restaurant_id", "id"),
        CheckConstraint("is_owner OR role_id IS NOT NULL", name="role_required"),
    )


class StaffWeek(Base):
    __tablename__ = "staff_weeks"
    restaurant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    week_start: Mapped[date] = mapped_column(Date, primary_key=True)
    version: Mapped[int] = mapped_column(Integer)
    published_at: Mapped[datetime] = _created_at()
    __table_args__ = (
        ForeignKeyConstraint(["restaurant_id"], ["restaurants.id"], ondelete="RESTRICT"),
        CheckConstraint("version > 0", name="version_positive"),
        CheckConstraint("extract(isodow from week_start) = 1", name="starts_monday"),
    )


class StaffShift(Base):
    __tablename__ = "staff_shifts"
    id: Mapped[uuid.UUID] = _uuid_pk()
    restaurant_id: Mapped[uuid.UUID] = _restaurant_id()
    week_start: Mapped[date] = mapped_column(Date)
    member_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        ForeignKeyConstraint(
            ["restaurant_id", "week_start"],
            ["staff_weeks.restaurant_id", "staff_weeks.week_start"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["restaurant_id", "member_id"],
            ["staff_memberships.restaurant_id", "staff_memberships.id"],
            ondelete="RESTRICT",
        ),
        CheckConstraint("ends_at > starts_at", name="end_after_start"),
        Index("ix_staff_shifts_restaurant_week", "restaurant_id", "week_start"),
        Index("ix_staff_shifts_restaurant_member", "restaurant_id", "member_id", "starts_at"),
    )


class StaffScheduleNotice(Base):
    __tablename__ = "staff_schedule_notices"

    restaurant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    member_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    week_start: Mapped[date] = mapped_column(Date, primary_key=True)
    version: Mapped[int] = mapped_column(Integer)
    seen_version: Mapped[int] = mapped_column(Integer, server_default=text("0"))

    __table_args__ = (
        ForeignKeyConstraint(
            ["restaurant_id", "week_start"],
            ["staff_weeks.restaurant_id", "staff_weeks.week_start"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["restaurant_id", "member_id"],
            ["staff_memberships.restaurant_id", "staff_memberships.id"],
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "version > 0 AND seen_version >= 0 AND seen_version <= version",
            name="valid_versions",
        ),
    )


class StaffClockEntry(Base):
    __tablename__ = "staff_clock_entries"
    id: Mapped[uuid.UUID] = _uuid_pk()
    restaurant_id: Mapped[uuid.UUID] = _restaurant_id()
    member_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    version: Mapped[int] = mapped_column(Integer)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        ForeignKeyConstraint(
            ["restaurant_id", "member_id"],
            ["staff_memberships.restaurant_id", "staff_memberships.id"],
            ondelete="RESTRICT",
        ),
        UniqueConstraint("restaurant_id", "member_id", "version"),
        CheckConstraint("ends_at IS NULL OR ends_at >= starts_at", name="end_after_start"),
        CheckConstraint("version > 0", name="version_positive"),
        Index(
            "ix_staff_clock_entries_open",
            "restaurant_id",
            "member_id",
            unique=True,
            postgresql_where=text("ends_at IS NULL"),
        ),
        Index("ix_staff_clock_entries_tenant_start", "restaurant_id", "starts_at"),
    )


class StaffSession(Base):
    __tablename__ = "staff_sessions"
    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    csrf: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = _created_at()
    last_seen: Mapped[datetime] = _created_at()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    __table_args__ = (ForeignKeyConstraint(["user_id"], ["staff_users.id"], ondelete="CASCADE"),)


class _StaffAuditFields:
    id: Mapped[uuid.UUID] = _uuid_pk()
    restaurant_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    actor_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    action: Mapped[str] = mapped_column(String(80))
    outcome: Mapped[str] = mapped_column(String(30))
    target: Mapped[str | None] = mapped_column(String(100))
    detail: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()


class StaffAudit(_StaffAuditFields, Base):
    __tablename__ = "staff_access_events"
    __table_args__ = (
        ForeignKeyConstraint(["restaurant_id"], ["restaurants.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["actor_id"], ["staff_users.id"], ondelete="RESTRICT"),
        Index("ix_staff_access_events_tenant_time", "restaurant_id", "created_at"),
    )


class StaffSensitiveAudit(_StaffAuditFields, Base):
    """Append-only history keeps actor and restaurant IDs if the originals are retired."""

    __tablename__ = "staff_sensitive_events"
    __table_args__ = (
        Index("ix_staff_sensitive_events_tenant_time", "restaurant_id", "created_at"),
    )


class StaffLoginLimit(Base):
    __tablename__ = "staff_login_limits"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    attempts: Mapped[int] = mapped_column(Integer)
    reset_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Ingredient(Base):
    """Something the kitchen buys, costed per ``base_unit`` in the restaurant's menu currency."""

    __tablename__ = "ingredients"

    id: Mapped[uuid.UUID] = _uuid_pk()
    restaurant_id: Mapped[uuid.UUID] = _restaurant_id()
    name: Mapped[str] = mapped_column(String(200))
    base_unit: Mapped[str] = mapped_column(String(10))
    unit_cost: Mapped[Decimal] = mapped_column(UNIT_COST)
    currency: Mapped[str] = mapped_column(String(3))
    # Restaurant-entered labels; dish allergens are derived from these (SCRUM-43).
    allergens: Mapped[list[str]] = _allergens()
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        # Costs use the restaurant's menu currency, so dish cost and price are comparable.
        ForeignKeyConstraint(
            ["restaurant_id", "currency"],
            ["restaurants.id", "restaurants.menu_currency"],
            ondelete="RESTRICT",
        ),
        UniqueConstraint("restaurant_id", "id"),
        UniqueConstraint("restaurant_id", "name"),
        CheckConstraint("btrim(name) <> ''", name="name_not_blank"),
        CheckConstraint(_in("base_unit", BASE_UNITS), name="base_unit_known"),
        CheckConstraint("unit_cost >= 0", name="unit_cost_not_negative"),
        CheckConstraint(_in("currency", SUPPORTED_CURRENCIES), name="currency_supported"),
        CheckConstraint("array_position(allergens, NULL) IS NULL", name="allergens_no_nulls"),
    )


class SupplierInvoice(Base):
    """A confirmed supplier invoice in the restaurant's costing currency."""

    __tablename__ = "supplier_invoices"
    id: Mapped[uuid.UUID] = _uuid_pk()
    restaurant_id: Mapped[uuid.UUID] = _restaurant_id()
    supplier: Mapped[str] = mapped_column(String(200))
    supplier_reference: Mapped[str | None] = mapped_column(String(100))
    invoice_date: Mapped[date] = mapped_column(Date)
    currency: Mapped[str] = mapped_column(String(3))
    idempotency_key: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    request_hash: Mapped[str] = mapped_column(String(64))
    confirmed_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    confirmed_at: Mapped[datetime] = _created_at()

    __table_args__ = (
        ForeignKeyConstraint(
            ["restaurant_id", "currency"],
            ["restaurants.id", "restaurants.menu_currency"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(["confirmed_by"], ["staff_users.id"], ondelete="RESTRICT"),
        UniqueConstraint("restaurant_id", "id"),
        UniqueConstraint("restaurant_id", "idempotency_key"),
        UniqueConstraint(
            "restaurant_id",
            "supplier",
            "supplier_reference",
            name="uq_supplier_invoices_supplier_reference",
        ),
        CheckConstraint("btrim(supplier) <> ''", name="supplier_not_blank"),
        CheckConstraint("request_hash ~ '^[0-9a-f]{64}$'", name="request_hash_sha256_hex"),
    )


class SupplierInvoiceLine(Base):
    """The confirmed quantity and unit cost in the unit used by the invoice."""

    __tablename__ = "supplier_invoice_lines"
    id: Mapped[uuid.UUID] = _uuid_pk()
    restaurant_id: Mapped[uuid.UUID] = _restaurant_id()
    invoice_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    ingredient_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    base_unit: Mapped[str] = mapped_column(String(10))
    unit: Mapped[str] = mapped_column(String(10))
    quantity: Mapped[Decimal] = mapped_column(STOCK_QUANTITY)
    unit_cost: Mapped[Decimal] = mapped_column(UNIT_COST)

    __table_args__ = (
        ForeignKeyConstraint(
            ["restaurant_id", "invoice_id"],
            ["supplier_invoices.restaurant_id", "supplier_invoices.id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["restaurant_id", "ingredient_id"],
            ["ingredients.restaurant_id", "ingredients.id"],
            ondelete="RESTRICT",
        ),
        UniqueConstraint("restaurant_id", "invoice_id", "ingredient_id"),
        UniqueConstraint("restaurant_id", "ingredient_id", "id"),
        CheckConstraint(_in("base_unit", BASE_UNITS), name="base_unit_known"),
        CheckConstraint(_in("unit", RECIPE_UNITS), name="unit_known"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("unit_cost >= 0", name="unit_cost_not_negative"),
    )


class IngredientCostChange(Base):
    """Append-only history of an ingredient's unit cost (SCRUM-42).

    Written by ``app.recipes.change_ingredient_cost`` in the same transaction as the
    new cost, so every price change says what it was, what it became, who and when.
    The cost is in the ingredient's currency (the restaurant's menu currency).
    """

    __tablename__ = "ingredient_cost_changes"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    restaurant_id: Mapped[uuid.UUID] = _restaurant_id()
    ingredient_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    old_unit_cost: Mapped[Decimal] = mapped_column(UNIT_COST)
    new_unit_cost: Mapped[Decimal] = mapped_column(UNIT_COST)
    # NULL when the change is not made by a signed-in staff member (seed, script).
    changed_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    invoice_line_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    changed_at: Mapped[datetime] = _created_at()

    __table_args__ = (
        # History belongs to the ingredient; an ingredient still used by a recipe
        # cannot be deleted (recipe_components RESTRICT), so used history stays.
        ForeignKeyConstraint(
            ["restaurant_id", "ingredient_id"],
            ["ingredients.restaurant_id", "ingredients.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(["changed_by"], ["staff_users.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["restaurant_id", "ingredient_id", "invoice_line_id"],
            [
                "supplier_invoice_lines.restaurant_id",
                "supplier_invoice_lines.ingredient_id",
                "supplier_invoice_lines.id",
            ],
            ondelete="RESTRICT",
        ),
        UniqueConstraint("invoice_line_id"),
        CheckConstraint("old_unit_cost >= 0", name="old_unit_cost_not_negative"),
        CheckConstraint("new_unit_cost >= 0", name="new_unit_cost_not_negative"),
        CheckConstraint("old_unit_cost <> new_unit_cost", name="cost_changes"),
        Index(
            "ix_ingredient_cost_changes_ingredient_time",
            "restaurant_id",
            "ingredient_id",
            "changed_at",
        ),
    )


class Recipe(Base):
    """A dish recipe (``menu_item_id`` set) or a sub-recipe such as a sauce.

    ``yield_quantity`` / ``yield_unit`` is what one batch makes, e.g. 1 piece (a
    portion) or 1000 g of sauce; cost per unit of yield is batch cost / yield.
    """

    __tablename__ = "recipes"

    id: Mapped[uuid.UUID] = _uuid_pk()
    restaurant_id: Mapped[uuid.UUID] = _restaurant_id()
    menu_item_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    name: Mapped[str] = mapped_column(String(200))
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    yield_quantity: Mapped[Decimal] = mapped_column(RECIPE_QUANTITY)
    yield_unit: Mapped[str] = mapped_column(String(10))
    # Set by the chef once every component is entered (SCRUM-43). Until then the
    # dish keeps its hand-entered allergens, so a half-entered recipe never hides one.
    is_complete: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        # Sub-recipes have no menu item, so the composite key below does not check the
        # restaurant for them; this direct key does.
        ForeignKeyConstraint(["restaurant_id"], ["restaurants.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["restaurant_id", "menu_item_id"],
            ["menu_items.restaurant_id", "menu_items.id"],
            ondelete="RESTRICT",
        ),
        UniqueConstraint("restaurant_id", "id"),
        UniqueConstraint("restaurant_id", "name"),
        # A menu item has at most one recipe (NULLs, i.e. sub-recipes, are not compared).
        UniqueConstraint("restaurant_id", "menu_item_id"),
        CheckConstraint("btrim(name) <> ''", name="name_not_blank"),
        CheckConstraint("yield_quantity > 0", name="yield_quantity_positive"),
        CheckConstraint(_in("yield_unit", RECIPE_UNITS), name="yield_unit_known"),
    )


class RecipeComponent(Base):
    """One line of a recipe: an ingredient or a sub-recipe, never both.

    ``quantity`` is the usable amount the recipe needs. ``yield_percent`` is the
    usable share of what is bought (e.g. 85 for onions after peeling), so the
    costed amount is ``quantity / (yield_percent / 100)``. Unit compatibility and
    sub-recipe cycles are checked by ``app.recipes``, not the database.
    """

    __tablename__ = "recipe_components"

    id: Mapped[uuid.UUID] = _uuid_pk()
    restaurant_id: Mapped[uuid.UUID] = _restaurant_id()
    recipe_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    ingredient_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    sub_recipe_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    quantity: Mapped[Decimal] = mapped_column(RECIPE_QUANTITY)
    unit: Mapped[str] = mapped_column(String(10))
    yield_percent: Mapped[Decimal] = mapped_column(
        Numeric(5, 2, asdecimal=True), server_default=text("100")
    )
    sort_order: Mapped[int] = _sort_order()
    created_at: Mapped[datetime] = _created_at()

    __table_args__ = (
        # Components belong to their recipe and are removed with it.
        ForeignKeyConstraint(
            ["restaurant_id", "recipe_id"],
            ["recipes.restaurant_id", "recipes.id"],
            ondelete="CASCADE",
            # Two FKs point at recipes; the default convention would name both the same.
            name="fk_recipe_components_recipe_id_recipes",
        ),
        ForeignKeyConstraint(
            ["restaurant_id", "ingredient_id"],
            ["ingredients.restaurant_id", "ingredients.id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["restaurant_id", "sub_recipe_id"],
            ["recipes.restaurant_id", "recipes.id"],
            ondelete="RESTRICT",
            name="fk_recipe_components_sub_recipe_id_recipes",
        ),
        UniqueConstraint("restaurant_id", "id"),
        UniqueConstraint("recipe_id", "ingredient_id"),
        UniqueConstraint("recipe_id", "sub_recipe_id"),
        CheckConstraint(
            "num_nonnulls(ingredient_id, sub_recipe_id) = 1", name="one_component_kind"
        ),
        CheckConstraint("sub_recipe_id IS NULL OR sub_recipe_id <> recipe_id", name="not_self"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint(_in("unit", RECIPE_UNITS), name="unit_known"),
        CheckConstraint("yield_percent > 0 AND yield_percent <= 100", name="yield_percent_range"),
        CheckConstraint("sort_order >= 0", name="sort_order_not_negative"),
        Index("ix_recipe_components_sub_recipe_id", "sub_recipe_id"),
    )


class Modifier(Base):
    """A choice on one dish, such as "No tahini" or "Extra halloumi" (SCRUM-29).

    What it does to the dish is recorded as ``ModifierEffect`` rows, so its effect on
    recipe cost and allergens is computed (``app.modifiers``), not typed as a label.
    """

    __tablename__ = "modifiers"

    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))

    id: Mapped[uuid.UUID] = _uuid_pk()
    restaurant_id: Mapped[uuid.UUID] = _restaurant_id()
    menu_item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    name: Mapped[str] = mapped_column(String(100))
    sort_order: Mapped[int] = _sort_order()
    created_at: Mapped[datetime] = _created_at()

    __table_args__ = (
        ForeignKeyConstraint(
            ["restaurant_id", "menu_item_id"],
            ["menu_items.restaurant_id", "menu_items.id"],
            ondelete="RESTRICT",
        ),
        UniqueConstraint("restaurant_id", "id"),
        UniqueConstraint("restaurant_id", "menu_item_id", "name"),
        CheckConstraint("btrim(name) <> ''", name="name_not_blank"),
        CheckConstraint("sort_order >= 0", name="sort_order_not_negative"),
    )


class ModifierEffect(Base):
    """One change a modifier makes to its dish's recipe.

    ``add`` puts an ingredient or sub-recipe on the dish (``quantity`` + ``unit`` per
    dish). ``remove`` takes one of the dish recipe's own components off, whole, so it
    has no quantity. A replacement is a ``remove`` plus an ``add``.
    """

    __tablename__ = "modifier_effects"

    id: Mapped[uuid.UUID] = _uuid_pk()
    restaurant_id: Mapped[uuid.UUID] = _restaurant_id()
    modifier_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    action: Mapped[str] = mapped_column(String(10))
    ingredient_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    sub_recipe_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    quantity: Mapped[Decimal | None] = mapped_column(RECIPE_QUANTITY)
    unit: Mapped[str | None] = mapped_column(String(10))
    sort_order: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    created_at: Mapped[datetime] = _created_at()

    __table_args__ = (
        # Effects belong to their modifier and are removed with it.
        ForeignKeyConstraint(
            ["restaurant_id", "modifier_id"],
            ["modifiers.restaurant_id", "modifiers.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["restaurant_id", "ingredient_id"],
            ["ingredients.restaurant_id", "ingredients.id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["restaurant_id", "sub_recipe_id"],
            ["recipes.restaurant_id", "recipes.id"],
            ondelete="RESTRICT",
        ),
        UniqueConstraint("restaurant_id", "id"),
        UniqueConstraint("modifier_id", "ingredient_id"),
        UniqueConstraint("modifier_id", "sub_recipe_id"),
        CheckConstraint(_in("action", MODIFIER_ACTIONS), name="action_known"),
        CheckConstraint(
            "num_nonnulls(ingredient_id, sub_recipe_id) = 1", name="one_component_kind"
        ),
        CheckConstraint(
            # IS NOT NULL is explicit: a CHECK passes when its result is NULL, so
            # "quantity > 0" alone would accept an add with no quantity.
            "(action = 'add' AND quantity IS NOT NULL AND quantity > 0 AND unit IS NOT NULL)"
            " OR (action = 'remove' AND quantity IS NULL AND unit IS NULL)",
            name="quantity_matches_action",
        ),
        CheckConstraint(f"unit IS NULL OR {_in('unit', RECIPE_UNITS)}", name="unit_known"),
        Index("ix_modifier_effects_sub_recipe_id", "sub_recipe_id"),
    )


class OrderItemModifier(Base):
    """A modifier chosen on one order line (SCRUM-39), such as "No tahini".

    The name is a snapshot, like the line's item name. The line's ``allergens`` already
    include the modifiers' effect, computed from the recipe when the order was placed,
    and stock deduction (SCRUM-44) reads the chosen modifiers from here.
    """

    __tablename__ = "order_item_modifiers"

    restaurant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    order_item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    modifier_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    # Where the modifier was in the request, so tickets list them in the order chosen.
    position: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(100))

    __table_args__ = (
        ForeignKeyConstraint(
            ["restaurant_id", "order_item_id"],
            ["order_items.restaurant_id", "order_items.id"],
            ondelete="RESTRICT",
        ),
        # A modifier that was ordered stays: past tickets and stock history refer to it.
        ForeignKeyConstraint(
            ["restaurant_id", "modifier_id"],
            ["modifiers.restaurant_id", "modifiers.id"],
            ondelete="RESTRICT",
        ),
        UniqueConstraint("order_item_id", "position"),
        CheckConstraint(f"position BETWEEN 0 AND {MAX_LINE_MODIFIERS - 1}", name="position_range"),
        CheckConstraint("btrim(name) <> ''", name="name_not_blank"),
    )


class StockMovement(Base):
    """Append-only stock ledger for one ingredient (SCRUM-44); on-hand stock is the sum.

    ``quantity`` is in the ingredient's ``base_unit``: negative when stock is used,
    positive when it arrives. A ``sale`` row is what one order line used, written once
    per (order line, ingredient) by ``app.stock`` in the order's transaction.
    """

    __tablename__ = "stock_movements"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    restaurant_id: Mapped[uuid.UUID] = _restaurant_id()
    ingredient_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    kind: Mapped[str] = mapped_column(String(20))
    quantity: Mapped[Decimal] = mapped_column(STOCK_QUANTITY)
    order_item_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = _created_at()

    __table_args__ = (
        ForeignKeyConstraint(
            ["restaurant_id", "ingredient_id"],
            ["ingredients.restaurant_id", "ingredients.id"],
            ondelete="RESTRICT",
        ),
        # Sales are financial history, like the order lines they come from.
        ForeignKeyConstraint(
            ["restaurant_id", "order_item_id"],
            ["order_items.restaurant_id", "order_items.id"],
            ondelete="RESTRICT",
        ),
        CheckConstraint(_in("kind", STOCK_MOVEMENT_KINDS), name="kind_known"),
        CheckConstraint("quantity <> 0", name="quantity_not_zero"),
        CheckConstraint(
            "(kind = 'sale' AND order_item_id IS NOT NULL AND quantity < 0)"
            " OR (kind <> 'sale' AND order_item_id IS NULL)",
            name="sale_matches_order_item",
        ),
        CheckConstraint("kind <> 'delivery' OR quantity > 0", name="delivery_adds_stock"),
        # One sale row per order line and ingredient: a retried deduction cannot double count.
        Index(
            "uq_stock_movements_sale",
            "order_item_id",
            "ingredient_id",
            unique=True,
            postgresql_where=text("order_item_id IS NOT NULL"),
        ),
        Index("ix_stock_movements_ingredient", "restaurant_id", "ingredient_id"),
    )


class StockProcessedOrderLine(Base):
    """Marks an order line whose stock deduction is done (SCRUM-44), even if it used nothing.

    Written with the line's ``sale`` rows, also when there are none (no recipe, an empty
    or fully removed recipe, or usage that rounds to zero), so a later retry never
    deducts a past sale against a recipe that changed since.
    """

    __tablename__ = "stock_processed_order_lines"

    restaurant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    order_item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    created_at: Mapped[datetime] = _created_at()

    __table_args__ = (
        ForeignKeyConstraint(
            ["restaurant_id", "order_item_id"],
            ["order_items.restaurant_id", "order_items.id"],
            ondelete="RESTRICT",
        ),
    )


class DiscountReason(Base):
    """One entry in a restaurant's short list of discount reasons (US-003).

    Reasons are retired with ``active = false`` rather than deleted, because past
    discounts point at them.
    """

    __tablename__ = "discount_reasons"

    id: Mapped[uuid.UUID] = _uuid_pk()
    restaurant_id: Mapped[uuid.UUID] = _restaurant_id()
    label: Mapped[str] = mapped_column(String(MAX_DISCOUNT_REASON_LENGTH))
    sort_order: Mapped[int] = _sort_order()
    active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    created_at: Mapped[datetime] = _created_at()

    __table_args__ = (
        ForeignKeyConstraint(["restaurant_id"], ["restaurants.id"], ondelete="RESTRICT"),
        UniqueConstraint("restaurant_id", "id"),
        UniqueConstraint("restaurant_id", "label"),
        CheckConstraint("btrim(label) <> ''", name="label_not_blank"),
        CheckConstraint("sort_order >= 0", name="sort_order_not_negative"),
    )


class OrderDiscount(Base):
    """A discount given on one order, with the reason recorded at that moment (US-003a).

    ``amount`` is always the money taken off, in the order's currency, computed by the
    server; ``percent`` is kept for percentage discounts so the receipt can show it.
    The reason label is a snapshot, so renaming a reason does not rewrite history.
    """

    __tablename__ = "order_discounts"

    id: Mapped[uuid.UUID] = _uuid_pk()
    restaurant_id: Mapped[uuid.UUID] = _restaurant_id()
    order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    reason_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    reason_label: Mapped[str] = mapped_column(String(MAX_DISCOUNT_REASON_LENGTH))
    kind: Mapped[str] = mapped_column(String(10))
    percent: Mapped[Decimal | None] = mapped_column(Numeric(5, 2, asdecimal=True))
    amount: Mapped[Decimal] = mapped_column(MONEY)
    currency: Mapped[str] = mapped_column(String(3))
    applied_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    # Client-generated per discount attempt; a retry with the same key must not duplicate.
    idempotency_key: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    request_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = _created_at()

    __table_args__ = (
        # Also pins the discount's currency to the order's currency.
        ForeignKeyConstraint(
            ["restaurant_id", "order_id", "currency"],
            ["orders.restaurant_id", "orders.id", "orders.currency"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["restaurant_id", "reason_id"],
            ["discount_reasons.restaurant_id", "discount_reasons.id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(["applied_by"], ["staff_users.id"], ondelete="RESTRICT"),
        UniqueConstraint("restaurant_id", "id"),
        UniqueConstraint("restaurant_id", "idempotency_key"),
        CheckConstraint(_in("kind", DISCOUNT_KINDS), name="kind_known"),
        CheckConstraint(
            "(kind = 'percent' AND percent IS NOT NULL AND percent > 0 AND percent <= 100)"
            " OR (kind = 'amount' AND percent IS NULL)",
            name="percent_matches_kind",
        ),
        CheckConstraint("amount > 0", name="amount_positive"),
        CheckConstraint(_in("currency", SUPPORTED_CURRENCIES), name="currency_supported"),
        CheckConstraint("btrim(reason_label) <> ''", name="reason_label_not_blank"),
        CheckConstraint("request_hash ~ '^[0-9a-f]{64}$'", name="request_hash_sha256_hex"),
        Index("ix_order_discounts_order_id", "order_id"),
    )


class ExchangeRate(Base):
    """The restaurant's LBP-per-USD rate. Rows are closed (``valid_to``), never updated in place,
    so every payment's stored rate can be traced to when it was set and by whom."""

    __tablename__ = "exchange_rates"

    id: Mapped[uuid.UUID] = _uuid_pk()
    restaurant_id: Mapped[uuid.UUID] = _restaurant_id()
    lbp_per_usd: Mapped[Decimal] = mapped_column(EXCHANGE_RATE)
    valid_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    valid_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # NULL only for seeded rates; staff changes always record who set the rate.
    set_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = _created_at()

    __table_args__ = (
        ForeignKeyConstraint(["restaurant_id"], ["restaurants.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["set_by"], ["staff_users.id"], ondelete="RESTRICT"),
        UniqueConstraint("restaurant_id", "id"),
        CheckConstraint("lbp_per_usd > 0", name="rate_positive"),
        CheckConstraint("valid_to IS NULL OR valid_to > valid_from", name="valid_range"),
        # At most one current rate per restaurant.
        Index(
            "uq_exchange_rates_current",
            "restaurant_id",
            unique=True,
            postgresql_where=text("valid_to IS NULL"),
        ),
    )


class Payment(Base):
    """One payment toward an order's bill (US-002a).

    ``tendered`` is what the guest handed over, in ``currency``. ``applied`` is what the
    bill was credited, in the order's currency. When the two currencies differ,
    ``exchange_rate`` (LBP per USD) is the rate used, so the receipt can print it.
    ``change_given`` is cash handed back, in ``currency``; card payments never overpay.
    """

    __tablename__ = "payments"

    id: Mapped[uuid.UUID] = _uuid_pk()
    restaurant_id: Mapped[uuid.UUID] = _restaurant_id()
    order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    order_currency: Mapped[str] = mapped_column(String(3))
    method: Mapped[str] = mapped_column(String(10))
    currency: Mapped[str] = mapped_column(String(3))
    tendered: Mapped[Decimal] = mapped_column(MONEY)
    tip: Mapped[Decimal] = mapped_column(MONEY, server_default=text("0"))
    exchange_rate: Mapped[Decimal | None] = mapped_column(EXCHANGE_RATE)
    applied: Mapped[Decimal] = mapped_column(MONEY)
    change_given: Mapped[Decimal] = mapped_column(MONEY, server_default=text("0"))
    recorded_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    # Client-generated per payment attempt; a retry with the same key must not duplicate.
    idempotency_key: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    request_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = _created_at()

    __table_args__ = (
        # Also pins order_currency to the order's real currency.
        ForeignKeyConstraint(
            ["restaurant_id", "order_id", "order_currency"],
            ["orders.restaurant_id", "orders.id", "orders.currency"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(["recorded_by"], ["staff_users.id"], ondelete="RESTRICT"),
        UniqueConstraint("restaurant_id", "id"),
        UniqueConstraint("restaurant_id", "idempotency_key"),
        CheckConstraint(_in("method", PAYMENT_METHODS), name="method_known"),
        CheckConstraint(_in("currency", SUPPORTED_CURRENCIES), name="currency_supported"),
        CheckConstraint(
            _in("order_currency", SUPPORTED_CURRENCIES), name="order_currency_supported"
        ),
        CheckConstraint("tendered > 0", name="tendered_positive"),
        CheckConstraint("applied >= 0 AND (applied > 0 OR tip > 0)", name="applied_positive"),
        CheckConstraint(
            "tip >= 0 AND tip <= tendered AND tip + change_given <= tendered",
            name="tip_within_tendered",
        ),
        CheckConstraint("change_given >= 0", name="change_not_negative"),
        CheckConstraint("method = 'cash' OR change_given = 0", name="change_only_for_cash"),
        CheckConstraint(
            "(currency = order_currency AND exchange_rate IS NULL)"
            " OR (currency <> order_currency AND exchange_rate IS NOT NULL AND exchange_rate > 0)",
            name="exchange_rate_matches_currency",
        ),
        CheckConstraint("request_hash ~ '^[0-9a-f]{64}$'", name="request_hash_sha256_hex"),
        Index("ix_payments_order_id", "order_id"),
    )


class AiQuestion(Base):
    """One owner question to the runtime model (ADR-0004 Rule 2), counted by ``app.ai.usage``.

    ``business_date`` follows the 04:00 rollover in the restaurant's timezone, like order
    numbers; every row counts toward that day's question limit, whatever its outcome.
    ``cost_usd`` comes from the provider's reported tokens; the month's sum over every
    restaurant is the deployment's spend checked against the server budget.
    """

    __tablename__ = "ai_questions"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    restaurant_id: Mapped[uuid.UUID] = _restaurant_id()
    business_date: Mapped[date] = mapped_column(Date)
    asked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    outcome: Mapped[str] = mapped_column(String(20))
    metric: Mapped[str | None] = mapped_column(String(40))
    model_calls: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    input_tokens: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    output_tokens: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    cost_usd: Mapped[Decimal] = mapped_column(AI_COST_USD, server_default=text("0"))

    __table_args__ = (
        ForeignKeyConstraint(["restaurant_id"], ["restaurants.id"], ondelete="RESTRICT"),
        CheckConstraint(_in("outcome", AI_QUESTION_OUTCOMES), name="outcome_known"),
        CheckConstraint(
            f"model_calls BETWEEN 0 AND {MAX_AI_MODEL_CALLS}", name="model_calls_range"
        ),
        CheckConstraint("input_tokens >= 0", name="input_tokens_not_negative"),
        CheckConstraint("output_tokens >= 0", name="output_tokens_not_negative"),
        CheckConstraint("cost_usd >= 0", name="cost_not_negative"),
        Index("ix_ai_questions_restaurant_id_business_date", "restaurant_id", "business_date"),
        Index("ix_ai_questions_asked_at", "asked_at"),
    )


TABLE_INCIDENT_KINDS = ("service_request", "remake")
ALERT_SUGGESTIONS = ("serve_ready", "check_station", "check_guest", "confirm_remake")
ALERT_ACTIONS = (*ALERT_SUGGESTIONS, "other")
ALERT_SIGNAL_FIELDS = (
    "(kind = 'wait' AND order_item_id IS NOT NULL AND item_name IS NOT NULL"
    " AND station_name IS NOT NULL AND usual_minutes > 0 AND waited_minutes > usual_minutes"
    " AND usual_minutes IS NOT NULL AND waited_minutes IS NOT NULL"
    " AND incident_id IS NULL AND incident_count IS NULL AND usual_count IS NULL)"
    " OR (kind IN ('service_request', 'remake') AND incident_id IS NOT NULL"
    " AND usual_count >= 0 AND incident_count > usual_count"
    " AND usual_count IS NOT NULL AND incident_count IS NOT NULL"
    " AND order_item_id IS NULL AND item_name IS NULL AND station_name IS NULL"
    " AND waited_minutes IS NULL AND usual_minutes IS NULL)"
)


class TableServiceIncident(Base):
    """One staff-recorded event on a dine-in bill, with safe retries."""

    __tablename__ = "table_service_incidents"

    id: Mapped[uuid.UUID] = _uuid_pk()
    restaurant_id: Mapped[uuid.UUID] = _restaurant_id()
    idempotency_key: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    recorded_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    kind: Mapped[str] = mapped_column(String(20))
    recorded_at: Mapped[datetime] = _created_at()

    __table_args__ = (
        ForeignKeyConstraint(
            ["restaurant_id", "order_id"],
            ["orders.restaurant_id", "orders.id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["restaurant_id", "recorded_by"],
            ["staff_memberships.restaurant_id", "staff_memberships.id"],
            ondelete="RESTRICT",
        ),
        UniqueConstraint("restaurant_id", "id"),
        UniqueConstraint("restaurant_id", "idempotency_key"),
        Index("ix_table_service_incidents_restaurant_order", "restaurant_id", "order_id"),
        CheckConstraint(_in("kind", TABLE_INCIDENT_KINDS), name="kind_known"),
    )


class ServiceAlert(Base):
    """One localized warning per deteriorating visit, addressed to its on-duty manager."""

    __tablename__ = "service_alerts"

    id: Mapped[uuid.UUID] = _uuid_pk()
    restaurant_id: Mapped[uuid.UUID] = _restaurant_id()
    business_date: Mapped[date] = mapped_column(Date)
    table_label: Mapped[str] = mapped_column(String(MAX_TABLE_LABEL_LENGTH))
    detected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # Existing warnings predate recipient tracking.
    recipient_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    kind: Mapped[str] = mapped_column(String(20), server_default=text("'wait'"))
    order_item_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    item_name: Mapped[str | None] = mapped_column(String(200))
    station_name: Mapped[str | None] = mapped_column(String(100))
    waited_minutes: Mapped[int | None] = mapped_column(Integer)
    usual_minutes: Mapped[int | None] = mapped_column(Integer)
    incident_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    incident_count: Mapped[int | None] = mapped_column(Integer)
    usual_count: Mapped[int | None] = mapped_column(Integer)
    suggestion: Mapped[str] = mapped_column(String(30))
    action: Mapped[str | None] = mapped_column(String(30))
    acted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    acted_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))

    __table_args__ = (
        ForeignKeyConstraint(["restaurant_id"], ["restaurants.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["acted_by"], ["staff_users.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["restaurant_id", "recipient_id"],
            ["staff_memberships.restaurant_id", "staff_memberships.id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["restaurant_id", "order_item_id"],
            ["order_items.restaurant_id", "order_items.id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["restaurant_id", "incident_id"],
            ["table_service_incidents.restaurant_id", "table_service_incidents.id"],
            ondelete="RESTRICT",
        ),
        UniqueConstraint("restaurant_id", "order_item_id"),
        Index("ix_service_alerts_restaurant_id_business_date", "restaurant_id", "business_date"),
        CheckConstraint("btrim(table_label) <> ''", name="table_label_not_blank"),
        CheckConstraint(ALERT_SIGNAL_FIELDS, name="signal_fields"),
        CheckConstraint(_in("suggestion", ALERT_SUGGESTIONS), name="suggestion_known"),
        CheckConstraint(f"action IS NULL OR {_in('action', ALERT_ACTIONS)}", name="action_known"),
        CheckConstraint(
            "(action IS NULL AND acted_at IS NULL AND acted_by IS NULL)"
            " OR (action IS NOT NULL AND acted_at IS NOT NULL AND acted_by IS NOT NULL)",
            name="action_recorded_whole",
        ),
    )


class ServiceWideNote(Base):
    """One note to the manager on duty that the whole restaurant is slow (SCRUM-106).

    Sent instead of a warning per table when at least half of the judged open tables
    are deteriorating, at most once per business day.
    """

    __tablename__ = "service_wide_notes"

    id: Mapped[uuid.UUID] = _uuid_pk()
    restaurant_id: Mapped[uuid.UUID] = _restaurant_id()
    business_date: Mapped[date] = mapped_column(Date)
    detected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    slow_tables: Mapped[int] = mapped_column(Integer)
    open_tables: Mapped[int] = mapped_column(Integer)

    __table_args__ = (
        ForeignKeyConstraint(["restaurant_id"], ["restaurants.id"], ondelete="RESTRICT"),
        UniqueConstraint("restaurant_id", "business_date"),
        CheckConstraint("slow_tables > 0", name="slow_tables_positive"),
        CheckConstraint("open_tables >= slow_tables", name="open_tables_cover_slow"),
    )
