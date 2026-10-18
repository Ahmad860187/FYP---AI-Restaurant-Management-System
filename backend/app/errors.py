"""One error envelope for every non-2xx response in the public API contract."""

from collections.abc import Collection, Sequence
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException


class ErrorDetail(BaseModel):
    """One problem, located like FastAPI locations, e.g. ["body", "lines", 0, "quantity"]."""

    location: list[str | int]
    code: str
    message: str


class ErrorResponse(BaseModel):
    """Stable machine-readable `code` plus a human message; see docs/api/README.md."""

    code: str = Field(examples=["menu_item_unavailable"])
    message: str
    details: list[ErrorDetail] = Field(default_factory=list)


class ApiError(Exception):
    """Raised by routes to return an agreed error code and HTTP status."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: Sequence[ErrorDetail] = (),
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = list(details)


def not_implemented(operation: str) -> ApiError:
    """Placeholder outcome for contract routes whose behaviour lands in later tickets."""

    return ApiError(
        HTTPStatus.NOT_IMPLEMENTED,
        "not_implemented",
        f"{operation} is defined by the SCRUM-129 contract but not implemented yet.",
    )


def error_responses(*statuses: int) -> dict[int | str, dict[str, Any]]:
    """OpenAPI `responses` entries that document the error envelope for each status."""

    return {
        status: {"model": ErrorResponse, "description": HTTPStatus(status).phrase}
        for status in statuses
    }


def _envelope(status_code: int, body: ErrorResponse) -> JSONResponse:
    return JSONResponse(status_code=status_code, content=body.model_dump(mode="json"))


async def _api_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, ApiError)
    return _envelope(
        exc.status_code, ErrorResponse(code=exc.code, message=exc.message, details=exc.details)
    )


def _public_location(
    location: Sequence[str | int], variant_tags: frozenset[str]
) -> list[str | int]:
    """Drop the request-variant tag Pydantic inserts, e.g. body/dine_in/lines -> body/lines."""

    if len(location) > 1 and location[0] == "body" and location[1] in variant_tags:
        return ["body", *location[2:]]
    return list(location)


async def _http_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    phrase = HTTPStatus(exc.status_code).phrase
    code = phrase.lower().replace(" ", "_").replace("-", "_")
    return _envelope(exc.status_code, ErrorResponse(code=code, message=str(exc.detail)))


def install_error_handlers(app: FastAPI, body_variant_tags: Collection[str] = ()) -> None:
    """Route framework and domain errors through the single ErrorResponse envelope.

    `body_variant_tags` are discriminator values of union request bodies (e.g. order
    channels); they are removed from error locations so clients see stable field paths.
    """

    tags = frozenset(body_variant_tags)

    async def validation_error(_: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, RequestValidationError)
        details = [
            ErrorDetail(
                location=_public_location(error["loc"], tags),
                code=error["type"],
                message=error["msg"],
            )
            for error in exc.errors()
        ]
        return _envelope(
            HTTPStatus.UNPROCESSABLE_ENTITY,
            ErrorResponse(
                code="validation_error",
                message="The request does not match the API contract.",
                details=details,
            ),
        )

    app.add_exception_handler(ApiError, _api_error)
    app.add_exception_handler(RequestValidationError, validation_error)
    app.add_exception_handler(StarletteHTTPException, _http_error)
