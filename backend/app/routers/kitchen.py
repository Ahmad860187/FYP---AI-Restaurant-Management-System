"""Kitchen station routes. Live updates use the WebSocket described in docs/api/README.md."""

from datetime import UTC, datetime
from http import HTTPStatus
from uuid import UUID

from fastapi import APIRouter, Depends

from app import kitchen_live, ordering, station_load
from app.dependencies import DatabaseSession
from app.errors import error_responses
from app.schemas.kitchen import (
    DefaultPrepTime,
    DefaultPrepTimeSet,
    LineStatusChange,
    LineStatusUpdate,
    Station,
    StationLoad,
    StationQueue,
)
from app.staff_auth import require

router = APIRouter(
    prefix="/restaurants/{restaurant_id}",
    tags=["kitchen"],
    responses=error_responses(401, 403, 503),
)


@router.get(
    "/stations",
    dependencies=[Depends(require("kitchen.read"))],
    response_model=list[Station],
    responses=error_responses(HTTPStatus.NOT_FOUND, HTTPStatus.UNPROCESSABLE_ENTITY),
    summary="List kitchen stations",
)
def list_stations(restaurant_id: UUID, session: DatabaseSession) -> list[Station]:
    """404 `restaurant_not_found`."""
    return ordering.list_stations(session, restaurant_id)


@router.get(
    "/stations/load",
    dependencies=[Depends(require("kitchen.read"))],
    response_model=list[StationLoad],
    responses=error_responses(HTTPStatus.NOT_FOUND, HTTPStatus.UNPROCESSABLE_ENTITY),
    summary="Warn about overloaded kitchen stations",
)
def get_station_loads(restaurant_id: UUID, session: DatabaseSession) -> list[StationLoad]:
    """Every station's open items against its measured normal level (SCRUM-108).

    One entry per station, so an overloaded station gives one warning naming its tables
    and the expected delay. 404 `restaurant_not_found`.
    """
    ordering.list_stations(session, restaurant_id)
    return station_load.station_loads(session, restaurant_id, datetime.now(UTC))


@router.get(
    "/stations/{station_id}/queue",
    dependencies=[Depends(require("kitchen.read"))],
    response_model=StationQueue,
    responses=error_responses(HTTPStatus.NOT_FOUND, HTTPStatus.UNPROCESSABLE_ENTITY),
    summary="Get a station's open tickets",
)
def get_station_queue(
    restaurant_id: UUID,
    station_id: UUID,
    session: DatabaseSession,
) -> StationQueue:
    """Only lines routed to this station and not yet served (US-019).

    404 `restaurant_not_found` or `station_not_found`.
    """
    return ordering.get_station_queue(session, restaurant_id, station_id)


@router.patch(
    "/order-lines/{order_line_id}",
    dependencies=[Depends(require("kitchen.update"))],
    response_model=LineStatusChange,
    responses=error_responses(
        HTTPStatus.NOT_FOUND,
        HTTPStatus.CONFLICT,
        HTTPStatus.UNPROCESSABLE_ENTITY,
    ),
    summary="Advance an order line's status",
)
def update_line_status(
    restaurant_id: UUID,
    order_line_id: UUID,
    update: LineStatusUpdate,
    session: DatabaseSession,
) -> LineStatusChange:
    """One-touch kitchen action. Repeating the current status is a no-op (double taps are safe).

    409 `invalid_status_transition` for any other jump.
    404 `restaurant_not_found` or `order_line_not_found`.
    """
    result = ordering.update_line_status(session, restaurant_id, order_line_id, update)
    session.commit()
    kitchen_live.line_changed(session, restaurant_id, result)
    return result


@router.put(
    "/menu-items/{menu_item_id}/default-prep-time",
    dependencies=[Depends(require("kitchen.update"))],
    response_model=DefaultPrepTimeSet,
    responses=error_responses(HTTPStatus.NOT_FOUND, HTTPStatus.UNPROCESSABLE_ENTITY),
    summary="Set a dish's default preparation time",
)
def set_default_prep_time(
    restaurant_id: UUID,
    menu_item_id: UUID,
    update: DefaultPrepTime,
    session: DatabaseSession,
) -> DefaultPrepTimeSet:
    """Used for start times while the dish has too little history (SCRUM-145 AC3).

    404 `restaurant_not_found` or `menu_item_not_found`.
    """
    result = ordering.set_default_prep_time(session, restaurant_id, menu_item_id, update)
    session.commit()
    return result
