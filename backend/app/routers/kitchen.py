"""Kitchen station routes. Live updates use the WebSocket described in docs/api/README.md."""

from http import HTTPStatus
from uuid import UUID

from fastapi import APIRouter

from app.errors import error_responses, not_implemented
from app.schemas.kitchen import LineStatusChange, LineStatusUpdate, Station, StationQueue

router = APIRouter(prefix="/restaurants/{restaurant_id}", tags=["kitchen"])


@router.get(
    "/stations",
    response_model=list[Station],
    responses=error_responses(
        HTTPStatus.NOT_FOUND, HTTPStatus.UNPROCESSABLE_ENTITY, HTTPStatus.NOT_IMPLEMENTED
    ),
    summary="List kitchen stations",
)
def list_stations(restaurant_id: UUID) -> list[Station]:
    """404 `restaurant_not_found`."""
    raise not_implemented("GET stations")


@router.get(
    "/stations/{station_id}/queue",
    response_model=StationQueue,
    responses=error_responses(
        HTTPStatus.NOT_FOUND, HTTPStatus.UNPROCESSABLE_ENTITY, HTTPStatus.NOT_IMPLEMENTED
    ),
    summary="Get a station's open tickets",
)
def get_station_queue(restaurant_id: UUID, station_id: UUID) -> StationQueue:
    """Only lines routed to this station and not yet served (US-019).

    404 `restaurant_not_found` or `station_not_found`.
    """
    raise not_implemented("GET station queue")


@router.patch(
    "/order-lines/{order_line_id}",
    response_model=LineStatusChange,
    responses=error_responses(
        HTTPStatus.NOT_FOUND,
        HTTPStatus.CONFLICT,
        HTTPStatus.UNPROCESSABLE_ENTITY,
        HTTPStatus.NOT_IMPLEMENTED,
    ),
    summary="Advance an order line's status",
)
def update_line_status(
    restaurant_id: UUID, order_line_id: UUID, update: LineStatusUpdate
) -> LineStatusChange:
    """One-touch kitchen action. Repeating the current status is a no-op (double taps are safe).

    409 `invalid_status_transition` for any other jump.
    404 `restaurant_not_found` or `order_line_not_found`.
    """
    raise not_implemented("PATCH order line status")
