"""Menu routes."""

from http import HTTPStatus
from uuid import UUID

from fastapi import APIRouter, Response

from app import ordering
from app.dependencies import DatabaseSession
from app.errors import error_responses
from app.schemas.menu import Menu

router = APIRouter(prefix="/restaurants/{restaurant_id}", tags=["menu"])


@router.get(
    "/menu",
    response_model=Menu,
    responses=error_responses(HTTPStatus.NOT_FOUND, HTTPStatus.UNPROCESSABLE_ENTITY),
    summary="Get the current menu",
)
def get_menu(restaurant_id: UUID, session: DatabaseSession, response: Response) -> Menu:
    """Guests and staff read the menu without an account (CF-08).

    404 `restaurant_not_found` when the restaurant does not exist.
    """
    response.headers["Cache-Control"] = "no-store"
    return ordering.get_menu(session, restaurant_id)
