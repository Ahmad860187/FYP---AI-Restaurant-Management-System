"""Authenticated, station-scoped WebSocket notifications with periodic authorization."""

import asyncio
import time
from queue import Empty
from uuid import UUID

from fastapi import APIRouter, Request, WebSocket, WebSocketDisconnect
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import ApiError
from app.kitchen_live import hub
from app.models import KitchenStation
from app.staff_auth import AuditEngine, get_identity, require, validate_origin

router = APIRouter()


def authorize(websocket: WebSocket, engine, restaurant: UUID, station: UUID) -> None:
    request = Request({**websocket.scope, "type": "http", "method": "GET"})
    validate_origin(request)
    with Session(engine, expire_on_commit=False) as session:
        identity = get_identity(request, session, engine)
        require("kitchen.read")(restaurant, request, session, engine, identity)
        if not session.scalar(
            select(KitchenStation.id).where(
                KitchenStation.restaurant_id == restaurant, KitchenStation.id == station
            )
        ):
            raise ApiError(404, "station_not_found", "Station was not found.")


@router.websocket("/ws/v1/restaurants/{restaurant_id}/stations/{station_id}")
async def station_events(
    websocket: WebSocket, restaurant_id: UUID, station_id: UUID, engine: AuditEngine
):
    queue = None
    try:
        await asyncio.to_thread(authorize, websocket, engine, restaurant_id, station_id)
        queue = hub.join(restaurant_id, station_id)
        await websocket.accept()
        # One receive task detects disconnects while notifications are quiet.
        receive = asyncio.create_task(websocket.receive_text())
        checked = 0.0
        try:
            while not receive.done():
                if time.monotonic() - checked >= 1:
                    await asyncio.to_thread(authorize, websocket, engine, restaurant_id, station_id)
                    checked = time.monotonic()
                while True:
                    try:
                        event = queue.get_nowait()
                    except Empty:
                        break
                    await websocket.send_json(event)
                done, _ = await asyncio.wait({receive}, timeout=0.25)
                if done:
                    receive.result()
                    receive = asyncio.create_task(websocket.receive_text())
        finally:
            receive.cancel()
            await asyncio.gather(receive, return_exceptions=True)
    except ApiError:
        await websocket.close(code=1008, reason="Staff access required. Refresh your session.")
    except WebSocketDisconnect:
        pass
    finally:
        if queue is not None:
            hub.leave(restaurant_id, station_id, queue)
