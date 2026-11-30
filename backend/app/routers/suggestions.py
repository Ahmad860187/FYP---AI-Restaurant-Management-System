"""Rank today’s actions and record an owner’s explicit decision (SCRUM-148)."""

from calendar import monthrange
from collections import defaultdict
from datetime import date
from decimal import Decimal
from itertools import zip_longest
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app import models as db
from app.dependencies import DatabaseSession
from app.errors import ApiError, error_responses
from app.insights import metrics, price_effect, suggestions
from app.routers.price_changes import PriceApproval, record_price_approval
from app.schemas.insights import Period
from app.schemas.suggestions import (
    DailySuggestion,
    DailySuggestions,
    SuggestionDecisionRequest,
    SuggestionDecisionResult,
    SuggestionEffect,
    SuggestionEvidence,
    SuggestionId,
    SuggestionPriceChange,
)
from app.staff_auth import Access, require

router = APIRouter(
    prefix="/restaurants/{restaurant_id}/insights/suggestions",
    tags=["insights"],
    responses=error_responses(401, 403, 404, 503),
)
ReportAccess = Annotated[Access, Depends(require("reports.read"))]
DecisionAccess = Annotated[Access, Depends(require("suggestions.decide"))]
LIMIT = 3
_SOURCE_ORDER = ("service", "cost", "sales", "prep")


def _visible(session: Session, tenant: UUID, today: date) -> list[DailySuggestion]:
    candidates = suggestions.candidates(session, tenant, today)
    # A decision stays attached to its material facts across business days.
    decision = db.SuggestionDecision
    decisions = {
        row.fingerprint: row
        for row in session.scalars(
            select(decision)
            .where(
                decision.restaurant_id == tenant,
                or_(
                    decision.fingerprint.in_([item.fingerprint for item in candidates]),
                    and_(decision.business_date == today, decision.execution_status == "applied"),
                ),
            )
            .order_by(decision.created_at.desc(), decision.fingerprint)
        )
    }
    by_source: dict[str, list[DailySuggestion]] = defaultdict(list)
    seen: set[str] = set()
    applied_dishes: set[str] = set()
    # Applying a price can remove the original candidate. Keep its receipt visible today.
    for recorded in decisions.values():
        if recorded.business_date == today and recorded.execution_status == "applied":
            receipt = DailySuggestion.model_validate(recorded.proposal)
            receipt.decision = "approved"
            receipt.execution_status = "applied"
            receipt.price_approval_id = recorded.price_approval_id
            by_source["cost"].append(receipt)
            applied_dishes.add(receipt.subject)
    for item in candidates:
        if item.fingerprint in seen or (item.kind == "cost" and item.subject in applied_dishes):
            continue
        seen.add(item.fingerprint)
        recorded = decisions.get(item.fingerprint)
        if recorded and (recorded.decision == "declined" or recorded.business_date != today):
            continue
        by_source[item.kind].append(
            DailySuggestion(
                id=item.fingerprint,
                kind=item.kind,
                subject=item.subject,
                title=item.title,
                title_key=item.title_key,
                title_params=item.title_params,
                expected_effect=SuggestionEffect(
                    amount=format(item.effect_amount, "f"), unit=item.effect_unit
                ),
                evidence=SuggestionEvidence.model_validate(item.evidence),
                price_change=item.price_change,
                decision=recorded.decision if recorded else None,
                execution_status=recorded.execution_status if recorded else None,
            )
        )
    # Money and minutes are incomparable. Prefer distinct sources within the daily cap.
    return [
        row
        for group in zip_longest(*(by_source[kind] for kind in _SOURCE_ORDER))
        for row in group
        if row is not None
    ][:LIMIT]


@router.get("", response_model=DailySuggestions, summary="List up to three evidence-backed actions")
def daily_suggestions(
    access: ReportAccess, session: DatabaseSession, response: Response
) -> DailySuggestions:
    """Use the restaurant's business day and current recorded evidence."""
    tenant = access.member.restaurant_id
    response.headers["Cache-Control"] = "no-store"
    context = metrics.restaurant_context(session, tenant)
    return DailySuggestions(
        business_date=context.today,
        timezone=context.timezone,
        can_decide=access.member.is_owner,
        suggestions=_visible(session, tenant, context.today),
    )


class SuggestionOutcomeRow(BaseModel):
    suggestion: DailySuggestion
    approved_on: date
    status: Literal["measuring", "measured", "uncertain", "unavailable"]
    reason: str | None
    measured_from: date | None = None
    currency: str | None = None
    margin_difference: str | None = None


class SuggestionOutcomeTotal(BaseModel):
    currency: str
    margin_difference: str
    action_count: int


class SuggestionOutcomes(BaseModel):
    month: str
    totals: list[SuggestionOutcomeTotal]
    actions: list[SuggestionOutcomeRow]


@router.get(
    "/outcomes",
    response_model=SuggestionOutcomes,
    responses=error_responses(422),
    summary="Show approved suggestions and measured results by approval month",
)
def suggestion_outcomes(
    access: ReportAccess,
    session: DatabaseSession,
    response: Response,
    month: Annotated[str | None, Query(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")] = None,
) -> SuggestionOutcomes:
    """Sum measured outcomes by currency and list all approved actions for the month."""
    tenant = access.member.restaurant_id
    response.headers["Cache-Control"] = "no-store"
    session.commit()
    session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
    context = metrics.restaurant_context(session, tenant)
    try:
        start = date.fromisoformat(f"{month}-01") if month else context.today.replace(day=1)
    except ValueError as exc:
        raise ApiError(422, "invalid_month", "Choose a valid approval month.") from exc
    end = start.replace(day=monthrange(start.year, start.month)[1])
    decision, price = db.SuggestionDecision, db.PriceChangeApproval
    rows = session.execute(
        select(decision, price)
        .outerjoin(
            price,
            and_(price.id == decision.price_approval_id, price.restaurant_id == tenant),
        )
        .where(
            decision.restaurant_id == tenant,
            decision.decision == "approved",
            decision.business_date.between(start, end),
        )
        .order_by(decision.business_date.desc(), decision.created_at.desc(), decision.fingerprint)
    )
    totals: dict[str, Decimal] = defaultdict(Decimal)
    counts: dict[str, int] = defaultdict(int)
    actions = []
    for recorded, approval in rows:
        snapshot = DailySuggestion.model_validate(recorded.proposal)
        snapshot.decision = "approved"
        snapshot.execution_status = recorded.execution_status
        snapshot.price_approval_id = approval.id if approval else None
        if approval is None:
            actions.append(
                SuggestionOutcomeRow(
                    suggestion=snapshot,
                    approved_on=recorded.business_date,
                    status="unavailable",
                    reason=(
                        "manual_followup"
                        if recorded.execution_status == "manual"
                        else "record_missing"
                    ),
                )
            )
            continue
        effect = price_effect.measure(session, approval, context.timezone, context.today)
        outcome = effect.outcome()
        difference = None
        if outcome.margin_difference is not None:
            difference = metrics.fixed(outcome.margin_difference)
            totals[approval.currency] += outcome.margin_difference
            counts[approval.currency] += 1
        actions.append(
            SuggestionOutcomeRow(
                suggestion=snapshot,
                approved_on=recorded.business_date,
                status=outcome.status,
                reason=outcome.reason,
                measured_from=effect.measured_from,
                currency=approval.currency,
                margin_difference=difference,
            )
        )
    session.add(
        db.StaffAudit(
            restaurant_id=tenant,
            actor_id=access.user_id,
            action="reports.read",
            outcome="allowed",
            target="suggestions:outcomes",
        )
    )
    session.commit()
    return SuggestionOutcomes(
        month=start.isoformat()[:7],
        totals=[
            SuggestionOutcomeTotal(
                currency=currency,
                margin_difference=metrics.fixed(total),
                action_count=counts[currency],
            )
            for currency, total in sorted(totals.items())
        ],
        actions=actions,
    )


def _saved_result(
    stored: db.SuggestionDecision, request: SuggestionDecisionRequest
) -> SuggestionDecisionResult:
    if stored.decision != request.decision:
        raise ApiError(409, "suggestion_already_decided", "A decision is already recorded.")
    if stored.execution_status == "applied":
        _check_confirmed_price(
            request, SuggestionPriceChange.model_validate(stored.proposal["price_change"])
        )
    return SuggestionDecisionResult(
        decision=stored.decision,
        execution_status=stored.execution_status,
        price_approval_id=stored.price_approval_id,
    )


def _check_confirmed_price(
    request: SuggestionDecisionRequest, quote: SuggestionPriceChange | None
) -> None:
    if quote is None and request.confirmed_price is None:
        return
    if quote and request.confirmed_price is None:
        raise ApiError(422, "price_confirmation_required", "Confirm the proposed price.")
    if quote is None or request.confirmed_price != Decimal(quote.proposed_price):
        raise ApiError(409, "suggestion_unavailable", "The suggestion changed. Refresh the list.")


@router.post(
    "/{suggestion_id}/decision",
    response_model=SuggestionDecisionResult,
    responses=error_responses(409, 422),
    summary="Record an owner's decision and apply an explicitly confirmed price",
)
def decide_suggestion(
    suggestion_id: SuggestionId,
    request: SuggestionDecisionRequest,
    access: DecisionAccess,
    session: DatabaseSession,
    response: Response,
) -> SuggestionDecisionResult:
    """An executable price and its decision commit together. Retries return the first result."""
    tenant = access.member.restaurant_id
    response.headers["Cache-Control"] = "no-store"
    stored = session.get(db.SuggestionDecision, (tenant, suggestion_id))
    if stored is not None:
        return _saved_result(stored, request)
    today = metrics.restaurant_context(session, tenant).today
    proposal = next(
        (row for row in _visible(session, tenant, today) if row.id == suggestion_id), None
    )
    if proposal is None:
        raise ApiError(409, "suggestion_unavailable", "The suggestion changed. Refresh the list.")
    quote = proposal.price_change if request.decision == "approved" else None
    _check_confirmed_price(request, quote)
    # require() locks the restaurant before reading the decision and the price.
    # Concurrent retries see the first committed decision before taking any action.
    execution_status = "manual" if request.decision == "approved" else "not_requested"
    approval_id = None
    if quote is not None:
        if "menu.prices.update" not in access.permissions:
            raise ApiError(403, "permission_denied", "You do not have permission for this action.")
        start, end = suggestions.price_review_dates(today)
        approval = record_price_approval(
            session,
            tenant,
            access.user_id,
            UUID(proposal.subject),
            PriceApproval(
                period=Period(start_date=start, end_date=end),
                seen_price=quote.current_price,
                price=quote.proposed_price,
            ),
            match_suggestion=True,
        )
        execution_status = "applied"
        approval_id = approval.id
    created = db.SuggestionDecision(
        restaurant_id=tenant,
        fingerprint=suggestion_id,
        business_date=today,
        decision=request.decision,
        execution_status=execution_status,
        price_approval_id=approval_id,
        reason=request.reason,
        proposal=proposal.model_dump(mode="json"),
    )
    session.add(created)
    session.add(
        db.StaffAudit(
            restaurant_id=tenant,
            actor_id=access.user_id,
            action="suggestions.decide",
            outcome="allowed",
            target=suggestion_id,
            detail=request.decision,
        )
    )
    result = _saved_result(created, request)
    session.commit()
    return result
