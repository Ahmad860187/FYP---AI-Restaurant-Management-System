"""Guest- and staff-facing menu read model."""

from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.common import Currency, Money


class MenuCategory(BaseModel):
    id: UUID
    name: str
    sort_order: int = Field(description="Ascending display order within the menu.")


class MenuItem(BaseModel):
    id: UUID
    category_id: UUID
    name: str
    description: str | None = None
    price: Money
    available: bool = Field(
        description="False means the item is shown but cannot be ordered right now (US-001)."
    )
    allergens: list[str] = Field(
        default_factory=list,
        description=(
            "Restaurant-entered labels for guests and the kitchen (US-019). "
            "Not verified dietary claims."
        ),
    )


class Menu(BaseModel):
    """Current menu snapshot for one restaurant; all prices share `currency`."""

    restaurant_id: UUID
    currency: Currency
    categories: list[MenuCategory]
    items: list[MenuItem]
