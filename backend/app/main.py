"""FastAPI entry point for the restaurant system foundation."""

import os
from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel


class HealthResponse(BaseModel):
    """Stable response returned by the service health endpoint."""

    status: Literal["ok"]
    service: str
    environment: str


app = FastAPI(
    title="FYP Restaurant API",
    summary="Foundation API for the restaurant management system",
    version="0.1.0",
)


@app.get("/", response_model=HealthResponse)
@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    """Confirm that the API process is ready to receive requests."""

    return HealthResponse(
        status="ok",
        service="fyp-restaurant-api",
        environment=os.getenv("APP_ENV", "development"),
    )
