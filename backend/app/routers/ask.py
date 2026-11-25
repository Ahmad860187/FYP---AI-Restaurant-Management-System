"""Owner questions in plain language (SCRUM-65 part 2, ADR-0004).

The only route that reaches the runtime model. Ordering, kitchen, payments and sign-in
never import this module or ``app.ai``.
"""

from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, Depends

from app.ai.anthropic_model import AnthropicModel
from app.ai.ask import ModelFactory, ask
from app.dependencies import DatabaseSession
from app.errors import error_responses
from app.models import StaffAudit
from app.schemas.ask import AskAnswer, AskRequest
from app.staff_auth import Access, require

router = APIRouter(
    prefix="/restaurants/{restaurant_id}/insights",
    tags=["insights"],
    responses=error_responses(401, 403, 404, 503),
)
ReportAccess = Annotated[Access, Depends(require("reports.read"))]


def get_language_model() -> ModelFactory:
    """The Claude adapter, built from the settings only once a question has a slot.

    Building it never calls the provider; tests replace this dependency with a fake.
    """
    return AnthropicModel


LanguageModelFactory = Annotated[ModelFactory, Depends(get_language_model)]


@router.post(
    "/ask",
    response_model=AskAnswer,
    responses=error_responses(HTTPStatus.UNPROCESSABLE_ENTITY),
    summary="Ask a question about the restaurant's figures in plain language",
)
def ask_question(
    body: AskRequest,
    access: ReportAccess,
    session: DatabaseSession,
    model_factory: LanguageModelFactory,
) -> AskAnswer:
    """`reports.read` plus CSRF/Origin. The model picks one metric and words the answer;
    the server runs the metric for the signed-in restaurant and fills in every figure.

    AI being off, a limit, the budget or a model failure is still HTTP 200, with
    `status: "unavailable"`, `unavailable_reason` and a fixed sentence the page shows.

    - 422 `validation_error`: an empty question or one over 500 characters.
    """
    restaurant_id, actor_id = access.member.restaurant_id, access.user_id
    answer = ask(session, restaurant_id, body.question, model_factory)
    session.add(
        StaffAudit(
            restaurant_id=restaurant_id,
            actor_id=actor_id,
            action="reports.read",
            outcome="allowed",
            target="ask",
        )
    )
    session.commit()
    return answer
