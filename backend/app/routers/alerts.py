"""Service alerts for the manager on duty (EP-13)."""

from datetime import UTC, datetime
from http import HTTPStatus
from uuid import UUID

from fastapi import APIRouter, Depends

from app import ordering, service_alerts
from app.dependencies import DatabaseSession
from app.errors import error_responses
from app.schemas.alerts import ServiceAlerts
from app.staff_auth import require

router = APIRouter(
    prefix="/restaurants/{restaurant_id}",
    tags=["alerts"],
    responses=error_responses(401, 403, 503),
)


@router.get(
    "/service-alerts",
    # The manager on duty: both the floor (orders) and the kitchen (stations) grants,
    # as in the default Manager role.
    dependencies=[Depends(require("orders.read")), Depends(require("kitchen.read"))],
    response_model=ServiceAlerts,
    responses=error_responses(HTTPStatus.NOT_FOUND, HTTPStatus.UNPROCESSABLE_ENTITY),
    summary="Check tables and list today's table warnings",
)
def get_service_alerts(restaurant_id: UUID, session: DatabaseSession) -> ServiceAlerts:
    """Judges every open dine-in table, records a warning the first time a visit leaves
    its normal range, and lists today's warnings (SCRUM-105). Repeating the request never
    warns twice about the same visit. 404 `restaurant_not_found`.
    """
    ordering.list_stations(session, restaurant_id)
    return service_alerts.check_tables(session, restaurant_id, datetime.now(UTC))
