"""Rank today’s actions and record an owner’s explicit decision (SCRUM-148)."""

from collections import defaultdict
from datetime import date
from itertools import zip_longest
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app import models as db
from app.dependencies import DatabaseSession
from app.errors import ApiError, error_responses
from app.insights import metrics, suggestions
from app.schemas.suggestions import (
    DailySuggestion,
    DailySuggestions,
    SuggestionDecisionRequest,
    SuggestionDecisionResult,
    SuggestionEffect,
    SuggestionEvidence,
    SuggestionId,
)
from app.staff_auth import Access, require

router = APIRouter(
    prefix="/restaurants/{restaurant_id}/insights/suggestions",
    tags=["insights"],
    responses=error_responses(401, 403, 404, 503),
)
ReportAccess = Annotated[Access, Depends(require("reports.read"))]
OwnerAccess = Annotated[Access, Depends(require("staff.manage"))]
LIMIT = 3
_SOURCE_ORDER = ("service", "cost", "sales", "prep")


def _visible(session: Session, tenant: UUID, today: date) -> list[DailySuggestion]:
    candidates = suggestions.candidates(session, tenant, today)
    if not candidates:
        return []
    # A decision stays attached to its material facts across business days.
    decisions = {
        row.fingerprint: row
        for row in session.scalars(
            select(db.SuggestionDecision).where(
                db.SuggestionDecision.restaurant_id == tenant,
                db.SuggestionDecision.fingerprint.in_([item.fingerprint for item in candidates]),
            )
        )
    }
    by_source: dict[str, list[DailySuggestion]] = defaultdict(list)
    seen: set[str] = set()
    for item in candidates:
        if item.fingerprint in seen:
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
                expected_effect=SuggestionEffect(
                    amount=format(item.effect_amount, "f"), unit=item.effect_unit
                ),
                evidence=SuggestionEvidence.model_validate(item.evidence),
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
    context = metrics._restaurant(session, tenant)
    return DailySuggestions(
        business_date=context.today,
        timezone=context.timezone,
        can_decide=access.member.is_owner,
        suggestions=_visible(session, tenant, context.today),
    )


def _saved_result(
    stored: db.SuggestionDecision, request: SuggestionDecisionRequest
) -> SuggestionDecisionResult:
    if stored.decision != request.decision:
        raise ApiError(409, "suggestion_already_decided", "A decision is already recorded.")
    return SuggestionDecisionResult(
        decision=stored.decision, execution_status=stored.execution_status
    )


@router.post(
    "/{suggestion_id}/decision",
    response_model=SuggestionDecisionResult,
    responses=error_responses(409, 422),
    summary="Record an owner’s approval or decline",
)
def decide_suggestion(
    suggestion_id: SuggestionId,
    request: SuggestionDecisionRequest,
    access: OwnerAccess,
    session: DatabaseSession,
    response: Response,
) -> SuggestionDecisionResult:
    """Retries return the first matching decision. An approval here records intent only."""
    tenant = access.member.restaurant_id
    response.headers["Cache-Control"] = "no-store"
    stored = session.get(db.SuggestionDecision, (tenant, suggestion_id))
    if stored is not None:
        return _saved_result(stored, request)
    today = metrics._restaurant(session, tenant).today
    proposal = next(
        (row for row in _visible(session, tenant, today) if row.id == suggestion_id), None
    )
    if proposal is None:
        # The read may have filtered out a decline just written by a concurrent request.
        stored = session.get(db.SuggestionDecision, (tenant, suggestion_id))
        if stored is not None:
            return _saved_result(stored, request)
        raise ApiError(409, "suggestion_unavailable", "The suggestion changed. Refresh the list.")
    execution = "not_requested"
    if request.decision == "approved":
        execution = "pending_integration" if proposal.kind == "cost" else "manual"
    decision = db.SuggestionDecision
    created = session.scalar(
        insert(decision)
        .values(
            restaurant_id=tenant,
            fingerprint=suggestion_id,
            business_date=today,
            decision=request.decision,
            execution_status=execution,
            reason=request.reason,
            proposal=proposal.model_dump(mode="json"),
        )
        .on_conflict_do_nothing(index_elements=[decision.restaurant_id, decision.fingerprint])
        .returning(decision)
    )
    if created is None:
        created = session.get_one(decision, (tenant, suggestion_id))
    else:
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
