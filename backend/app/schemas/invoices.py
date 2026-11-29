"""Manual supplier invoice confirmation and price evidence (SCRUM-72)."""

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints, field_validator

from app.schemas.common import Currency
from app.schemas.staff import Input


class InvoiceLineInput(Input):
    ingredient_id: UUID
    unit: Literal["g", "kg", "ml", "l", "piece"]
    quantity: Decimal = Field(gt=0, max_digits=14, decimal_places=3)
    unit_cost: Decimal = Field(ge=0, max_digits=14, decimal_places=6)


class InvoiceConfirmation(Input):
    supplier: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    supplier_reference: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
        | None
    ) = None
    invoice_date: date
    currency: Currency
    lines: list[InvoiceLineInput] = Field(min_length=1, max_length=100)

    @field_validator("lines")
    @classmethod
    def single_cost_per_ingredient(cls, lines: list[InvoiceLineInput]) -> list[InvoiceLineInput]:
        if len({line.ingredient_id for line in lines}) != len(lines):
            raise ValueError("Each ingredient must appear on only one line.")
        return lines


class InvoiceReceipt(BaseModel):
    id: UUID


class InvoiceIngredient(BaseModel):
    id: UUID
    name: str
    base_unit: str


class InvoiceIngredients(BaseModel):
    currency: Currency
    ingredients: list[InvoiceIngredient]


class InvoiceCostPreview(BaseModel):
    ingredient_id: UUID
    base_unit: Literal["g", "ml", "piece"]
    current_base_unit_cost: str
    new_base_unit_cost: str
    large_increase: bool


class InvoicePreview(BaseModel):
    lines: list[InvoiceCostPreview]


class InvoicePriceSource(BaseModel):
    """The confirmed invoice line used for the new unit cost."""

    invoice_id: UUID
    line_id: UUID
    supplier: str
    supplier_reference: str | None = None
    invoice_date: date
    quantity: str
    unit: str
    unit_cost: str
    base_unit: str
    exact_base_unit_cost: str
    currency: Currency
