"""Staff-only menu configuration routes."""

import json
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app import menu_configuration as configuration
from app import models as db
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


def _dish_allergens(session: DatabaseSession, tenant: UUID) -> dict[UUID, list[str]]:
    return {
        dish_id: sorted(set(allergens))
        for dish_id, allergens in session.execute(
            select(db.MenuItem.id, db.MenuItem.allergens).where(db.MenuItem.restaurant_id == tenant)
        )
    }


def _modifier_allergens(
    snapshot: schema.MenuConfiguration, entry_id: UUID, base: list[str]
) -> list[str] | None:
    choice = next((choice for choice in snapshot.modifiers if choice.id == entry_id), None)
    if choice is None or not choice.is_active or choice.impact is None:
        return None
    return sorted(
        (set(base) - set(choice.impact.allergens_removed)) | set(choice.impact.allergens_added)
    )


def _save(save, session, access: Access, entry_id, body, response):
    # Build the response before committing, so a failed validation never leaves half
    # an edit or an audit record. The write-access check already locks the restaurant.
    tenant = access.member.restaurant_id
    try:
        before = _dish_allergens(session, tenant)
        is_recipe = isinstance(body, schema.RecipeConfig)
        old_modifier = None
        if not is_recipe and body.version:
            old_modifier = _modifier_allergens(
                configuration.read(session, tenant), entry_id, before.get(body.menu_item_id, [])
            )
        save(session, tenant, entry_id, body)
        snapshot = configuration.read(session, tenant)
        if is_recipe:
            changes = {
                str(dish_id): {"before": before[dish_id], "after": allergens}
                for dish_id, allergens in _dish_allergens(session, tenant).items()
                if allergens != before[dish_id]
            }
        else:
            new_modifier = _modifier_allergens(snapshot, entry_id, before[body.menu_item_id])
            changes = (
                {str(body.menu_item_id): {"before": old_modifier, "after": new_modifier}}
                if old_modifier != new_modifier
                else {}
            )
        detail = {
            "entry": "recipe" if is_recipe else "modifier",
            "old_version": body.version or None,
            "new_version": body.version + 1,
        }
        if changes:
            detail["allergen_changes"] = changes
        session.add(
            db.StaffAudit(
                restaurant_id=tenant,
                actor_id=access.user_id,
                action=RECIPE_MANAGE,
                outcome="allowed",
                target=str(entry_id),
                detail=json.dumps(detail),
            )
        )
        session.commit()
    except RecipeError as exc:
        raise ApiError(422, "invalid_menu_configuration", str(exc)) from exc
    except IntegrityError as exc:
        if exc.orig.sqlstate != "23505":
            raise
        if exc.orig.diag.constraint_name in {"pk_recipes", "pk_modifiers"}:
            raise ApiError(404, "configuration_not_found", "The entry was not found.") from exc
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
    return _save(configuration.save_recipe, session, access, recipe_id, body, response)


@router.put("/modifiers/{modifier_id}", responses=WRITE_ERRORS)
def put_modifier(
    modifier_id: UUID,
    body: schema.ModifierConfig,
    access: Editor,
    session: DatabaseSession,
    response: Response,
) -> schema.MenuConfiguration:
    """Create, replace or deactivate a dish modifier."""
    return _save(configuration.save_modifier, session, access, modifier_id, body, response)
