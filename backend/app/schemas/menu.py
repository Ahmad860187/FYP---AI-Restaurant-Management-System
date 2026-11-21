"""Guest- and staff-facing menu read model."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.common import Currency, Money

MenuLanguage = Literal["en", "ar", "fr"]
"""Interface languages (US-049). Matches the frontend's language picker."""

TRANSLATIONS_DESCRIPTION = (
    "Text per interface language (US-049). Only translated languages are present; for any "
    "other language, show the original text."
)


class CategoryTranslation(BaseModel):
    name: str


class ItemTranslation(BaseModel):
    name: str
    description: str | None = Field(
        default=None, description="Null when not translated: show the original description."
    )


class MenuCategory(BaseModel):
    id: UUID
    name: str = Field(description="Original name, as the restaurant entered it.")
    sort_order: int = Field(description="Ascending display order within the menu.")
    translations: dict[MenuLanguage, CategoryTranslation] = Field(
        default_factory=dict, description=TRANSLATIONS_DESCRIPTION
    )


class MenuModifier(BaseModel):
    """A choice on one dish, such as "No tahini" (SCRUM-29). Not priced: it changes the
    recipe, so the kitchen ticket's allergens, but not what the guest pays."""

    id: UUID
    name: str


class MenuItem(BaseModel):
    id: UUID
    category_id: UUID
    sort_order: int = Field(description="Ascending display order within its category.")
    name: str = Field(description="Original name; order lines and kitchen tickets keep this.")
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
    translations: dict[MenuLanguage, ItemTranslation] = Field(
        default_factory=dict, description=TRANSLATIONS_DESCRIPTION
    )
    modifiers: list[MenuModifier] = Field(
        default_factory=list,
        description=(
            "Modifiers staff can choose for this dish (US-010a), in display order. Send "
            "their ids as an order line's `modifier_ids`."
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
