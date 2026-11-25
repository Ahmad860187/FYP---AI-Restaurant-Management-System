"""Owner questions answered by safe metric functions (SCRUM-65, part 1: no AI yet)."""

from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, Body, Depends

from app.dependencies import DatabaseSession
from app.errors import error_responses
from app.insights import metrics
from app.models import StaffAudit
from app.schemas.insights import MetricCatalog, MetricQuery, MetricResult
from app.staff_auth import Access, require

router = APIRouter(
    prefix="/restaurants/{restaurant_id}/insights",
    tags=["insights"],
    responses=error_responses(401, 403, 404, 503),
)
ReportAccess = Annotated[Access, Depends(require("reports.read"))]


@router.get("/metrics", response_model=MetricCatalog, summary="List the metrics a question can use")
def list_metrics(access: ReportAccess, session: DatabaseSession) -> MetricCatalog:
    """Name, description and JSON Schema of each metric's parameters, for a future model's
    tool list. `reports.read`. The restaurant is never a parameter."""
    return metrics.catalog(session, access.member.restaurant_id)


@router.post(
    "/metrics/query",
    response_model=MetricResult,
    responses=error_responses(HTTPStatus.UNPROCESSABLE_ENTITY),
    summary="Compute one metric with its interpretation and evidence",
)
def query_metric(
    query: Annotated[MetricQuery, Body(discriminator="metric")],
    access: ReportAccess,
    session: DatabaseSession,
) -> MetricResult:
    """Read-only. `reports.read` plus CSRF/Origin. Figures are exact decimal strings per
    currency; `status` is `unavailable` (with a reason) instead of a made-up zero.

    - 422 `validation_error`: unknown metric or field (a `restaurant_id` is rejected).
    - 422 `period_in_future`: the period starts after today's business day.
    - 404 `not_found`: the caller is not active staff of this restaurant (the same
      answer whether or not it exists).
    - 403 `permission_denied`: staff without `reports.read`.
    """
    restaurant_id = access.member.restaurant_id
    result = metrics.run(session, restaurant_id, query)
    session.add(
        StaffAudit(
            restaurant_id=restaurant_id,
            actor_id=access.user_id,
            action="reports.read",
            outcome="allowed",
            target=query.metric,
        )
    )
    session.commit()
    return result
