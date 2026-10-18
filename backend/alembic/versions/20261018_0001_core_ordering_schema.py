"""Core ordering schema (SCRUM-128).

Restaurants, kitchen stations, menu items with price history, orders, order
items and order-item status history. Generated from app/models.py with
autogenerate and reviewed by hand; tests/test_schema.py checks they stay equal.

Revision ID: 0001
Revises:
Create Date: 2026-10-18 21:49:16.728979
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "restaurants",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("btrim(name) <> ''", name=op.f("ck_restaurants_name_not_blank")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_restaurants")),
    )
    op.create_table(
        "kitchen_stations",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("restaurant_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("btrim(name) <> ''", name=op.f("ck_kitchen_stations_name_not_blank")),
        sa.ForeignKeyConstraint(
            ["restaurant_id"],
            ["restaurants.id"],
            name=op.f("fk_kitchen_stations_restaurant_id_restaurants"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kitchen_stations")),
        sa.UniqueConstraint(
            "restaurant_id", "id", name=op.f("uq_kitchen_stations_restaurant_id_id")
        ),
        sa.UniqueConstraint(
            "restaurant_id", "name", name=op.f("uq_kitchen_stations_restaurant_id_name")
        ),
    )
    op.create_table(
        "orders",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("restaurant_id", sa.UUID(), nullable=False),
        sa.Column("idempotency_key", sa.UUID(), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("currency IN ('USD', 'LBP')", name=op.f("ck_orders_currency_supported")),
        sa.ForeignKeyConstraint(
            ["restaurant_id"],
            ["restaurants.id"],
            name=op.f("fk_orders_restaurant_id_restaurants"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_orders")),
        sa.UniqueConstraint(
            "restaurant_id", "id", "currency", name=op.f("uq_orders_restaurant_id_id_currency")
        ),
        sa.UniqueConstraint("restaurant_id", "id", name=op.f("uq_orders_restaurant_id_id")),
        sa.UniqueConstraint(
            "restaurant_id", "idempotency_key", name=op.f("uq_orders_restaurant_id_idempotency_key")
        ),
    )
    op.create_table(
        "menu_items",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("restaurant_id", sa.UUID(), nullable=False),
        sa.Column("station_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("category", sa.String(length=100), nullable=False),
        sa.Column("is_available", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("btrim(category) <> ''", name=op.f("ck_menu_items_category_not_blank")),
        sa.CheckConstraint("btrim(name) <> ''", name=op.f("ck_menu_items_name_not_blank")),
        sa.ForeignKeyConstraint(
            ["restaurant_id", "station_id"],
            ["kitchen_stations.restaurant_id", "kitchen_stations.id"],
            name=op.f("fk_menu_items_restaurant_id_kitchen_stations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id"],
            ["restaurants.id"],
            name=op.f("fk_menu_items_restaurant_id_restaurants"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_menu_items")),
        sa.UniqueConstraint("restaurant_id", "id", name=op.f("uq_menu_items_restaurant_id_id")),
    )
    op.create_table(
        "menu_item_prices",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("restaurant_id", sa.UUID(), nullable=False),
        sa.Column("menu_item_id", sa.UUID(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("amount", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column(
            "valid_from",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("valid_to", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "currency IN ('USD', 'LBP')", name=op.f("ck_menu_item_prices_currency_supported")
        ),
        sa.CheckConstraint("amount >= 0", name=op.f("ck_menu_item_prices_amount_not_negative")),
        sa.CheckConstraint(
            "valid_to IS NULL OR valid_to > valid_from",
            name=op.f("ck_menu_item_prices_valid_range"),
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id", "menu_item_id"],
            ["menu_items.restaurant_id", "menu_items.id"],
            name=op.f("fk_menu_item_prices_restaurant_id_menu_items"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_menu_item_prices")),
    )
    op.create_index(
        "uq_menu_item_prices_current",
        "menu_item_prices",
        ["menu_item_id", "currency"],
        unique=True,
        postgresql_where=sa.text("valid_to IS NULL"),
    )
    op.create_table(
        "order_items",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("restaurant_id", sa.UUID(), nullable=False),
        sa.Column("order_id", sa.UUID(), nullable=False),
        sa.Column("menu_item_id", sa.UUID(), nullable=False),
        sa.Column("station_id", sa.UUID(), nullable=False),
        sa.Column("item_name", sa.String(length=200), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("unit_price", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column(
            "status", sa.String(length=20), server_default=sa.text("'queued'"), nullable=False
        ),
        sa.Column(
            "status_changed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "currency IN ('USD', 'LBP')", name=op.f("ck_order_items_currency_supported")
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'preparing', 'ready', 'served', 'cancelled')",
            name=op.f("ck_order_items_status_known"),
        ),
        sa.CheckConstraint("quantity > 0", name=op.f("ck_order_items_quantity_positive")),
        sa.CheckConstraint("unit_price >= 0", name=op.f("ck_order_items_unit_price_not_negative")),
        sa.ForeignKeyConstraint(
            ["restaurant_id", "menu_item_id"],
            ["menu_items.restaurant_id", "menu_items.id"],
            name=op.f("fk_order_items_restaurant_id_menu_items"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id", "order_id", "currency"],
            ["orders.restaurant_id", "orders.id", "orders.currency"],
            name=op.f("fk_order_items_restaurant_id_orders"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id", "station_id"],
            ["kitchen_stations.restaurant_id", "kitchen_stations.id"],
            name=op.f("fk_order_items_restaurant_id_kitchen_stations"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_order_items")),
        sa.UniqueConstraint("restaurant_id", "id", name=op.f("uq_order_items_restaurant_id_id")),
    )
    op.create_index("ix_order_items_order_id", "order_items", ["order_id"], unique=False)
    op.create_index(
        "ix_order_items_station_queue",
        "order_items",
        ["restaurant_id", "station_id", "status"],
        unique=False,
    )
    op.create_table(
        "order_item_status_events",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("restaurant_id", sa.UUID(), nullable=False),
        sa.Column("order_item_id", sa.UUID(), nullable=False),
        sa.Column("from_status", sa.String(length=20), nullable=True),
        sa.Column("to_status", sa.String(length=20), nullable=False),
        sa.Column(
            "changed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "from_status IS NULL OR from_status IN ('queued', 'preparing', 'ready', 'served', 'cancelled')",
            name=op.f("ck_order_item_status_events_from_status_known"),
        ),
        sa.CheckConstraint(
            "to_status IN ('queued', 'preparing', 'ready', 'served', 'cancelled')",
            name=op.f("ck_order_item_status_events_to_status_known"),
        ),
        sa.CheckConstraint(
            "from_status IS NULL OR from_status <> to_status",
            name=op.f("ck_order_item_status_events_status_changes"),
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id", "order_item_id"],
            ["order_items.restaurant_id", "order_items.id"],
            name=op.f("fk_order_item_status_events_restaurant_id_order_items"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_order_item_status_events")),
    )
    op.create_index(
        "ix_order_item_status_events_item_time",
        "order_item_status_events",
        ["order_item_id", "changed_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_order_item_status_events_item_time", table_name="order_item_status_events")
    op.drop_table("order_item_status_events")
    op.drop_index("ix_order_items_station_queue", table_name="order_items")
    op.drop_index("ix_order_items_order_id", table_name="order_items")
    op.drop_table("order_items")
    op.drop_index(
        "uq_menu_item_prices_current",
        table_name="menu_item_prices",
        postgresql_where=sa.text("valid_to IS NULL"),
    )
    op.drop_table("menu_item_prices")
    op.drop_table("menu_items")
    op.drop_table("orders")
    op.drop_table("kitchen_stations")
    op.drop_table("restaurants")
