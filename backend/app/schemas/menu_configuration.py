"""Staff-only recipe and modifier configuration."""

from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.schemas.common import Currency

Unit = Literal["g", "kg", "ml", "l", "piece"]
Quantity = Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=3)]
RecipeName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
ModifierName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]


class NamedReference(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str


class IngredientReference(NamedReference):
    base_unit: Unit


class ComponentReference(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    ingredient_id: UUID | None = None
    sub_recipe_id: UUID | None = None

    @model_validator(mode="after")
    def exactly_one_reference(self):
        if (self.ingredient_id is None) == (self.sub_recipe_id is None):
            raise ValueError("Choose one ingredient or sub-recipe.")
        return self


class RecipeComponentConfig(ComponentReference):
    quantity: Quantity
    unit: Unit
    yield_percent: Annotated[Decimal, Field(gt=0, le=100, decimal_places=2)]


class RecipeConfig(BaseModel):
    version: int = Field(ge=0, le=2_147_483_647, description="Use 0 to create a new recipe.")
    name: RecipeName
    menu_item_id: UUID | None
    yield_quantity: Quantity
    yield_unit: Unit
    is_complete: bool
    components: list[RecipeComponentConfig]


class ConfiguredRecipe(RecipeConfig):
    id: UUID
    unit_cost: Decimal
    allergens: list[str]
    allergens_complete: bool


class ModifierEffectConfig(ComponentReference):
    action: Literal["add", "remove"]
    quantity: Quantity | None = None
    unit: Unit | None = None

    @model_validator(mode="after")
    def match_action(self):
        if self.action == "add" and (self.quantity is None or self.unit is None):
            raise ValueError("An addition needs a quantity and a unit.")
        if self.action == "remove" and (self.quantity is not None or self.unit is not None):
            raise ValueError("A removal takes the whole component.")
        return self


class ModifierConfig(BaseModel):
    version: int = Field(ge=0, le=2_147_483_647, description="Use 0 to create a new modifier.")
    menu_item_id: UUID
    name: ModifierName
    is_active: bool
    effects: list[ModifierEffectConfig]


class ModifierImpactView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    cost_delta: Decimal
    allergens_added: list[str]
    allergens_removed: list[str]


class ConfiguredModifier(ModifierConfig):
    id: UUID
    impact: ModifierImpactView | None
    configuration_error: str | None = None


class MenuConfiguration(BaseModel):
    currency: Currency
    dishes: list[NamedReference]
    ingredients: list[IngredientReference]
    recipes: list[ConfiguredRecipe]
    modifiers: list[ConfiguredModifier]
