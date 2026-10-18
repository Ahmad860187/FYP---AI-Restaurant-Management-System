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
    sort_order: int = Field(description="Ascending display order within its category.")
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
    """Current menu snapshot for one restaurant."""

    restaurant_id: UUID
    currency: Currency = Field(
        description=(
            "The restaurant's single menu currency (USD in Sprint 1). Every price on the menu "
            "and every order total is in this currency; showing a second currency is a later "
            "feature."
        )
    )
    categories: list[MenuCategory]
    items: list[MenuItem]
