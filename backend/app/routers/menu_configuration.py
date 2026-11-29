"""Staff-only menu configuration routes."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from sqlalchemy.exc import IntegrityError

from app import menu_configuration as configuration
from app.dependencies import DatabaseSession
from app.errors import ApiError, error_responses
from app.permissions import RECIPE_MANAGE
from app.recipes import RecipeError
from app.schemas import menu_configuration as schema
from app.staff_auth import Access, require

router = APIRouter(
    prefix="/restaurants/{restaurant_id}/menu/configuration", tags=["menu-configuration"]
)
Editor = Annotated[Access, Depends(require(RECIPE_MANAGE))]
READ_ERRORS = error_responses(401, 403, 404, 422, 503)
WRITE_ERRORS = {**READ_ERRORS, **error_responses(409)}


@router.get("", responses=READ_ERRORS)
def get_menu_configuration(
    access: Editor, session: DatabaseSession, response: Response
) -> schema.MenuConfiguration:
    """Read recipes, modifier impacts and the restaurant's editable catalog."""
    response.headers["Cache-Control"] = "no-store"
    return configuration.read(session, access.member.restaurant_id)


def _save(save, session, tenant, entry_id, body, response):
    # Build the response before committing, so a failed validation never leaves half
    # a recipe or a modifier with only some of its effects.
    try:
        save(session, tenant, entry_id, body)
        snapshot = configuration.read(session, tenant)
        session.commit()
    except RecipeError as exc:
        raise ApiError(422, "invalid_menu_configuration", str(exc)) from exc
    except IntegrityError as exc:
        if exc.orig.sqlstate != "23505":
            raise
        raise ApiError(409, "configuration_exists", "This name or dish is already in use.") from exc
    response.headers["Cache-Control"] = "no-store"
    return snapshot


@router.put("/recipes/{recipe_id}", responses=WRITE_ERRORS)
def put_recipe(
    recipe_id: UUID,
    body: schema.RecipeConfig,
    access: Editor,
    session: DatabaseSession,
    response: Response,
) -> schema.MenuConfiguration:
    """Create or replace a dish recipe or sub-recipe."""
    return _save(
        configuration.save_recipe, session, access.member.restaurant_id, recipe_id, body, response
    )


@router.put("/modifiers/{modifier_id}", responses=WRITE_ERRORS)
def put_modifier(
    modifier_id: UUID,
    body: schema.ModifierConfig,
    access: Editor,
    session: DatabaseSession,
    response: Response,
) -> schema.MenuConfiguration:
    """Create, replace or deactivate a dish modifier."""
    return _save(
        configuration.save_modifier,
        session,
        access.member.restaurant_id,
        modifier_id,
        body,
        response,
    )
