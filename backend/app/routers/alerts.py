"""Service alerts for the manager on duty (EP-13)."""

from datetime import UTC, datetime
from http import HTTPStatus
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Response

from app import service_alerts, table_incidents
from app.dependencies import DatabaseSession
from app.errors import error_responses
from app.permissions import SCHEDULE_MANAGE
from app.schemas.alerts import AlertAction, ServiceAlerts, TableAlert, TableIncidentCreate
from app.staff_auth import Access, require

router = APIRouter(
    prefix="/restaurants/{restaurant_id}",
    tags=["alerts"],
    responses=error_responses(401, 403, 503),
)

_floor_and_kitchen = [Depends(require("orders.read")), Depends(require("kitchen.read"))]
ManagerAccess = Annotated[Access, Depends(require(SCHEDULE_MANAGE))]
OrderAccess = Annotated[Access, Depends(require("orders.create"))]
IncidentKey = Annotated[
    UUID,
    Header(alias="Idempotency-Key", description="Reuse the same UUID when retrying a log entry."),
]


@router.post(
    "/orders/{order_id}/table-incidents",
    status_code=HTTPStatus.NO_CONTENT,
    responses=error_responses(404, 409, 422),
    summary="Log a service request or remake on an open dine-in bill",
)
def record_table_incident(
    restaurant_id: UUID,
    order_id: UUID,
    body: TableIncidentCreate,
    key: IncidentKey,
    access: OrderAccess,
    session: DatabaseSession,
) -> None:
    """Record one event without changing the kitchen ticket, inventory or bill.

    Paid and fully discounted bills have no balance and are closed to new incidents.
    """
    today = service_alerts.business_date(session, restaurant_id)
    table_incidents.record(
        session, restaurant_id, today, order_id, access.member.id, key, body.kind
    )


@router.get(
    "/service-alerts",
    dependencies=_floor_and_kitchen,
    response_model=ServiceAlerts,
    responses=error_responses(404, 422),
    summary="Check tables and list today's warnings for an eligible manager",
)
def get_service_alerts(
    restaurant_id: UUID, access: ManagerAccess, session: DatabaseSession, response: Response
) -> ServiceAlerts:
    """Judge open dine-in visits and share warnings when no manager has clocked in."""
    response.headers["Cache-Control"] = "no-store"
    return service_alerts.check_tables(session, restaurant_id, access.member.id, access.user_id)


@router.post(
    "/service-alerts/{alert_id}/action",
    dependencies=_floor_and_kitchen,
    response_model=TableAlert,
    responses=error_responses(404, 422),
    summary="Record what the manager did about a table warning",
)
def record_alert_action(
    restaurant_id: UUID,
    alert_id: UUID,
    action: AlertAction,
    access: ManagerAccess,
    session: DatabaseSession,
) -> TableAlert:
    """One touch, attached to the visit's warning (SCRUM-107). The first record stays."""
    return service_alerts.record_action(
        session,
        restaurant_id,
        alert_id,
        action,
        access.user_id,
        access.member.id,
        datetime.now(UTC),
    )
