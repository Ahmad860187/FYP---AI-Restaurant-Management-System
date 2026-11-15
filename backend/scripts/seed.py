"""Load synthetic development data: ``python -m scripts.seed`` (from ``backend/``).

Idempotent: every row has a fixed UUID derived from a readable key and is
inserted with ON CONFLICT DO NOTHING, so running it again changes nothing.
All data is invented; there are no real restaurants, guests or employees.
The frontend reads these menu rows through the API. Allergen labels are
illustrative, not verified dietary claims.
"""

import hashlib
import json
import uuid
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import Engine, String, exists, literal, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db import get_engine
from app.models import (
    DiscountReason,
    ExchangeRate,
    KitchenStation,
    MenuCategory,
    MenuCategoryTranslation,
    MenuItem,
    MenuItemPrice,
    MenuItemTranslation,
    MenuItemUnavailability,
    Order,
    OrderItem,
    OrderItemStatusEvent,
    Restaurant,
)
from app.order_numbers import allocate_display_number

_NAMESPACE = uuid.UUID("5c0d7d2e-6f1b-4a43-9a51-128000000000")


def seed_id(key: str) -> uuid.UUID:
    return uuid.uuid5(_NAMESPACE, key)


RESTAURANT_ID = seed_id("restaurant:demo")
CURRENCY = "USD"

STATIONS = {
    "cold": "Cold mezze",
    "grill": "Grill",
    "fryer": "Fryer",
    "bar": "Bar",
    "pastry": "Pastry",
}

# Display order follows the list order.
CATEGORIES = ["Mezze", "Mains", "Sides", "Drinks", "Dessert"]


@dataclass(frozen=True)
class SeedItem:
    name: str
    description: str
    category: str
    station: str
    price: str
    allergens: tuple[str, ...] = ()
    available: bool = True


# Items keep their list order within a category (sort_order).
MENU = {
    "hummus": SeedItem(
        "Hummus & warm pita",
        "Silky chickpeas, tahini, olive oil",
        "Mezze",
        "cold",
        "6.50",
        ("Sesame", "Wheat"),
    ),
    "fattoush": SeedItem(
        "Garden fattoush", "Crisp greens, sumac, toasted pita", "Mezze", "cold", "8.00", ("Wheat",)
    ),
    "halloumi": SeedItem(
        "Grilled halloumi", "Golden cheese, herbs, lemon", "Mezze", "grill", "9.50", ("Milk",)
    ),
    "chicken": SeedItem(
        "Lemon herb chicken", "Chargrilled chicken, seasonal greens", "Mains", "grill", "16.50"
    ),
    "fries": SeedItem(
        "Za’atar fries", "Crispy potatoes, za’atar, sea salt", "Sides", "fryer", "5.00", ("Sesame",)
    ),
    "lemonade": SeedItem("Mint lemonade", "Fresh lemon, garden mint, ice", "Drinks", "bar", "4.50"),
    "coffee": SeedItem(
        "Iced oat latte", "Double espresso, oat milk, ice", "Drinks", "bar", "5.50", ("Oats",)
    ),
    "cake": SeedItem(
        "Pistachio cloud",
        "Soft sponge, cream, pistachio",
        "Dessert",
        "pastry",
        "7.50",
        ("Pistachio", "Milk", "Egg", "Wheat"),
        available=False,
    ),
}

# Arabic and French menu text (US-049). Gaps are deliberate: the iced latte has no
# translated description and the pistachio cloud no translation at all, so the
# demo shows the original text as the fallback.
CATEGORY_TRANSLATIONS = {
    "Mezze": {"ar": "مازة", "fr": "Mezzés"},
    "Mains": {"ar": "أطباق رئيسية", "fr": "Plats"},
    "Sides": {"ar": "أطباق جانبية", "fr": "Accompagnements"},
    "Drinks": {"ar": "مشروبات", "fr": "Boissons"},
    "Dessert": {"ar": "حلويات", "fr": "Desserts"},
}
# key -> language -> (name, description or None)
ITEM_TRANSLATIONS = {
    "hummus": {
        "ar": ("حمص مع خبز دافئ", "حمص ناعم، طحينة، زيت زيتون"),
        "fr": ("Houmous et pita chaude", "Pois chiches onctueux, tahini, huile d’olive"),
    },
    "fattoush": {
        "ar": ("فتوش", "خضار مقرمشة، سماق، خبز محمّص"),
        "fr": ("Fattouche du jardin", "Salade croquante, sumac, pita grillée"),
    },
    "halloumi": {
        "ar": ("حلوم مشوي", "جبنة ذهبية، أعشاب، ليمون"),
        "fr": ("Halloumi grillé", "Fromage doré, herbes, citron"),
    },
    "chicken": {
        "ar": ("دجاج بالليمون والأعشاب", "دجاج مشوي على الفحم، خضار موسمية"),
        "fr": ("Poulet citron et herbes", "Poulet grillé au charbon, légumes de saison"),
    },
    "fries": {
        "ar": ("بطاطا بالزعتر", "بطاطا مقرمشة، زعتر، ملح بحري"),
        "fr": ("Frites au zaatar", "Pommes de terre croustillantes, zaatar, sel de mer"),
    },
    "lemonade": {
        "ar": ("ليموناضة بالنعناع", "ليمون طازج، نعناع، ثلج"),
        "fr": ("Citronnade à la menthe", "Citron frais, menthe du jardin, glaçons"),
    },
    "coffee": {"ar": ("لاتيه مثلج بحليب الشوفان", None)},
}

# The restaurant's short list of discount reasons (SCRUM-24), in display order.
DISCOUNT_REASONS = ["Long wait", "Dish not right", "Regular guest", "Manager goodwill"]
# Synthetic LBP-per-USD rate so mixed-currency payments work in development (SCRUM-22).
EXCHANGE_RATE = Decimal("89500")

# One dine-in sample order so kitchen screens have something to show.
SAMPLE_ORDER_ID = seed_id("order:sample-1")
SAMPLE_TABLE = "T12"
# (menu key, quantity, note, statuses so far)
SAMPLE_LINES = [
    ("hummus", 2, None, ["queued", "preparing"]),
    ("chicken", 1, "No onions", ["queued"]),
    ("lemonade", 2, None, ["queued", "preparing", "ready"]),
]


def request_hash(body: dict) -> str:
    """SHA-256 of canonical JSON (sorted keys, no spaces).

    Illustrative for the seed only: SCRUM-130 owns the exact normalization of the
    validated request, per docs/api/README.md.
    """

    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _insert_ignore(session: Session, model: type, rows: list[dict]) -> None:
    if rows:
        session.execute(insert(model).values(rows).on_conflict_do_nothing())


def _seed_menu(session: Session) -> None:
    _insert_ignore(
        session,
        Restaurant,
        [{"id": RESTAURANT_ID, "name": "Demo Restaurant (synthetic)", "menu_currency": CURRENCY}],
    )
    _insert_ignore(
        session,
        KitchenStation,
        [
            {"id": seed_id(f"station:{key}"), "restaurant_id": RESTAURANT_ID, "name": name}
            for key, name in STATIONS.items()
        ],
    )
    _insert_ignore(
        session,
        MenuCategory,
        [
            {
                "id": seed_id(f"category:{name}"),
                "restaurant_id": RESTAURANT_ID,
                "name": name,
                "sort_order": position,
            }
            for position, name in enumerate(CATEGORIES)
        ],
    )
    items = []
    for key, item in MENU.items():
        same_category = [k for k, other in MENU.items() if other.category == item.category]
        items.append(
            {
                "id": seed_id(f"menu:{key}"),
                "restaurant_id": RESTAURANT_ID,
                "category_id": seed_id(f"category:{item.category}"),
                "station_id": seed_id(f"station:{item.station}"),
                "name": item.name,
                "description": item.description,
                "sort_order": same_category.index(key),
                "allergens": list(item.allergens),
                "is_available": item.available,
            }
        )
    _insert_ignore(session, MenuItem, items)
    # An unavailable dish always has an open unavailability period (SCRUM-38). Read the
    # flag from the database, not MENU: a dish the kitchen has restored stays restored,
    # and one that already has an open period (or closed history) keeps it.
    still_unavailable = select(
        MenuItem.restaurant_id, MenuItem.id, literal("sold_out", String)
    ).where(
        MenuItem.restaurant_id == RESTAURANT_ID,
        MenuItem.is_available.is_(False),
        ~exists().where(
            MenuItemUnavailability.restaurant_id == MenuItem.restaurant_id,
            MenuItemUnavailability.menu_item_id == MenuItem.id,
            MenuItemUnavailability.ended_at.is_(None),
        ),
    )
    session.execute(
        insert(MenuItemUnavailability)
        .from_select(["restaurant_id", "menu_item_id", "reason"], still_unavailable)
        .on_conflict_do_nothing()
    )
    _insert_ignore(
        session,
        MenuItemPrice,
        [
            {
                "id": seed_id(f"price:{key}:{CURRENCY}"),
                "restaurant_id": RESTAURANT_ID,
                "menu_item_id": seed_id(f"menu:{key}"),
                "currency": CURRENCY,
                "amount": Decimal(item.price),
            }
            for key, item in MENU.items()
        ],
    )
    _insert_ignore(
        session,
        MenuCategoryTranslation,
        [
            {
                "restaurant_id": RESTAURANT_ID,
                "category_id": seed_id(f"category:{category}"),
                "language": language,
                "name": name,
            }
            for category, names in CATEGORY_TRANSLATIONS.items()
            for language, name in names.items()
        ],
    )
    _insert_ignore(
        session,
        MenuItemTranslation,
        [
            {
                "restaurant_id": RESTAURANT_ID,
                "menu_item_id": seed_id(f"menu:{key}"),
                "language": language,
                "name": name,
                "description": description,
            }
            for key, texts in ITEM_TRANSLATIONS.items()
            for language, (name, description) in texts.items()
        ],
    )


def _seed_sample_order(session: Session) -> None:
    exists = session.scalar(select(Order.id).where(Order.id == SAMPLE_ORDER_ID))
    if exists:
        # Re-running must not consume another display number or duplicate history.
        return

    body = {
        "channel": "dine_in",
        "table_label": SAMPLE_TABLE,
        "lines": [
            {"menu_item_id": str(seed_id(f"menu:{key}")), "quantity": quantity, "notes": note}
            for key, quantity, note, _ in SAMPLE_LINES
        ],
    }
    business_date, display_number = allocate_display_number(session, RESTAURANT_ID)
    session.execute(
        insert(Order).values(
            id=SAMPLE_ORDER_ID,
            restaurant_id=RESTAURANT_ID,
            idempotency_key=seed_id("order:sample-1:idempotency"),
            request_hash=request_hash(body),
            channel="dine_in",
            table_label=SAMPLE_TABLE,
            business_date=business_date,
            display_number=display_number,
            currency=CURRENCY,
        )
    )

    items, events = [], []
    for key, quantity, note, statuses in SAMPLE_LINES:
        item = MENU[key]
        item_id = seed_id(f"order:sample-1:item:{key}")
        items.append(
            {
                "id": item_id,
                "restaurant_id": RESTAURANT_ID,
                "order_id": SAMPLE_ORDER_ID,
                "menu_item_id": seed_id(f"menu:{key}"),
                "station_id": seed_id(f"station:{item.station}"),
                "item_name": item.name,
                "quantity": quantity,
                "notes": note,
                "allergens": list(item.allergens),
                "unit_price": Decimal(item.price),
                "currency": CURRENCY,
                "status": statuses[-1],
            }
        )
        events.extend(
            {
                "restaurant_id": RESTAURANT_ID,
                "order_item_id": item_id,
                "from_status": previous,
                "to_status": status,
            }
            for previous, status in zip([None, *statuses], statuses, strict=False)
        )
    session.execute(insert(OrderItem).values(items))
    session.execute(insert(OrderItemStatusEvent).values(events))


def _seed_discount_reasons(session: Session) -> None:
    _insert_ignore(
        session,
        DiscountReason,
        [
            {
                "id": seed_id(f"discount-reason:{label}"),
                "restaurant_id": RESTAURANT_ID,
                "label": label,
                "sort_order": index,
            }
            for index, label in enumerate(DISCOUNT_REASONS)
        ],
    )


def _seed_exchange_rate(session: Session) -> None:
    # Skipped when the restaurant already has a current rate, so a rate set by staff is kept.
    if session.scalar(
        select(ExchangeRate.id).where(
            ExchangeRate.restaurant_id == RESTAURANT_ID, ExchangeRate.valid_to.is_(None)
        )
    ):
        return
    _insert_ignore(
        session,
        ExchangeRate,
        [
            {
                "id": seed_id("exchange-rate:initial"),
                "restaurant_id": RESTAURANT_ID,
                "lbp_per_usd": EXCHANGE_RATE,
            }
        ],
    )


def seed(session: Session) -> None:
    _seed_menu(session)
    _seed_discount_reasons(session)
    _seed_exchange_rate(session)
    _seed_sample_order(session)


def run(engine: Engine | None = None) -> None:
    with Session(engine or get_engine()) as session, session.begin():
        seed(session)


if __name__ == "__main__":
    run()
    print("Seeded synthetic development data for 'Demo Restaurant (synthetic)'.")
