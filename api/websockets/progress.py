"""WebSocket endpoint for real-time workflow progress updates."""

from __future__ import annotations

import asyncio
import json
import logging

from fastapi import WebSocket, WebSocketDisconnect

logger = logging.getLogger(__name__)

# Connected clients
_clients: list[WebSocket] = []


async def linkedin_progress_ws(websocket: WebSocket):
    """WebSocket endpoint for LinkedIn workflow progress.
    
    Clients connect to receive real-time updates about:
    - Job processing progress
    - Manual entry requests
    - Workflow completion/failure
    """
    await websocket.accept()
    _clients.append(websocket)
    logger.info("WebSocket client connected (%d total)", len(_clients))

    try:
        while True:
            # Keep connection alive, receive any client messages
            data = await websocket.receive_text()
            # Client can send commands like {"action": "cancel"}
            logger.debug("WS received: %s", data)
    except WebSocketDisconnect:
        _clients.remove(websocket)
        logger.info("WebSocket client disconnected (%d remaining)", len(_clients))


async def broadcast_progress(message: dict):
    """Broadcast a progress update to all connected WebSocket clients."""
    if not _clients:
        return
    
    payload = json.dumps(message)
    disconnected = []
    
    for client in _clients:
        try:
            await client.send_text(payload)
        except Exception:
            disconnected.append(client)
    
    for client in disconnected:
        _clients.remove(client)
