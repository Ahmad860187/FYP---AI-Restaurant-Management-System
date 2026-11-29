"""FastAPI entry point for the restaurant system foundation."""

import asyncio
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel

from app.db import DatabaseNotConfiguredError, get_engine
from app.errors import install_error_handlers
from app.insights.daily_findings import run_scheduler
from app.insights.metrics import METRICS
from app.routers import (
    alerts,
    ask,
    bills,
    brief,
    evidence,
    giveaways,
    insights,
    invoices,
    kitchen,
    kitchen_events,
    margin_losers,
    menu,
    menu_configuration,
    orders,
    price_changes,
    price_rises,
    staff,
    suggestions,
)
from app.schemas.orders import OrderChannel

API_PREFIX = "/api/v1"


class HealthResponse(BaseModel):
    """Stable response returned by the service health endpoint."""

    status: Literal["ok"]
    service: str
    environment: str


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    if os.getenv("DAILY_FINDINGS_SCHEDULER", "on").strip().lower() == "off":
        yield
        return

    try:
        engine = get_engine()
    except DatabaseNotConfiguredError:
        yield
        return

    stop = asyncio.Event()
    scheduler = asyncio.create_task(run_scheduler(engine, stop))
    try:
        yield
    finally:
        stop.set()
        await scheduler


app = FastAPI(
    title="FYP Restaurant API",
    summary="Foundation API for the restaurant management system",
    version="0.1.0",
    lifespan=lifespan,
)
install_error_handlers(
    app, body_variant_tags=[*(channel.value for channel in OrderChannel), *METRICS]
)
app.include_router(kitchen_events.router)
for module in (
    menu,
    menu_configuration,
    orders,
    kitchen,
    staff,
    bills,
    insights,
    ask,
    evidence,
    brief,
    giveaways,
    price_rises,
    alerts,
    invoices,
    margin_losers,
    price_changes,
    suggestions,
):
    app.include_router(module.router, prefix=API_PREFIX)


@app.get("/", response_model=HealthResponse)
@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    """Confirm that the API process is ready to receive requests."""

    return HealthResponse(
        status="ok",
        service="fyp-restaurant-api",
        environment=os.getenv("APP_ENV", "development"),
    )
