"""Menu routes."""

from http import HTTPStatus
from uuid import UUID

from fastapi import APIRouter

from app.errors import error_responses, not_implemented
from app.schemas.menu import Menu

router = APIRouter(prefix="/restaurants/{restaurant_id}", tags=["menu"])


@router.get(
    "/menu",
    response_model=Menu,
    responses=error_responses(
        HTTPStatus.NOT_FOUND, HTTPStatus.UNPROCESSABLE_ENTITY, HTTPStatus.NOT_IMPLEMENTED
    ),
    summary="Get the current menu",
)
def get_menu(restaurant_id: UUID) -> Menu:
    """Guests and staff read the menu without an account (CF-08).

    404 `restaurant_not_found` when the restaurant does not exist.
    """
    raise not_implemented("GET menu")
