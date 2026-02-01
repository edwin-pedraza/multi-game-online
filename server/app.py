import argparse
import asyncio
import json
import time
from dataclasses import dataclass
from typing import Callable, Optional

import websockets
from websockets.server import Headers, Request, Response, ServerConnection


def log_event(message: str) -> None:
    print(f"{time.strftime('%H:%M:%S')} {message}")


def format_peer(websocket: websockets.WebSocketServerProtocol) -> str:
    peer = websocket.remote_address
    if not peer:
        return "unknown"
    return f"{peer[0]}:{peer[1]}"


async def process_request(
    connection: ServerConnection, request: Request
) -> Response | None:
    # If a browser hits the WS port, return a clear HTTP response instead of a stack trace.
    upgrade = request.headers.get("Upgrade", "")
    if upgrade.lower() != "websocket":
        body = b"This is a WebSocket endpoint. Use ws://<host>:8765 in the app."
        headers = Headers()
        headers["Content-Type"] = "text/plain"
        headers["Content-Length"] = str(len(body))
        return Response(426, "Upgrade Required", headers, body)
    return None


@dataclass
class ClientState:
    name: str
    room: str


class RoomServer:
    def __init__(self) -> None:
        self.rooms: dict[str, set[websockets.WebSocketServerProtocol]] = {}
        self.clients: dict[websockets.WebSocketServerProtocol, ClientState] = {}

    async def broadcast(self, room: str, payload: dict) -> None:
        if room not in self.rooms:
            return
        message = json.dumps(payload)
        targets = list(self.rooms[room])
        if not targets:
            return
        await asyncio.gather(*(client.send(message) for client in targets), return_exceptions=True)

    async def send_room_snapshot(self, room: str) -> None:
        players = [
            state.name
            for client, state in self.clients.items()
            if state.room == room and client in self.rooms.get(room, set())
        ]
        await self.broadcast(room, {"type": "room_snapshot", "players": players})

    async def handle_join(self, websocket: websockets.WebSocketServerProtocol, payload: dict) -> None:
        name = str(payload.get("name", "")).strip()
        room = str(payload.get("room", "")).strip()
        if not name or not room:
            await websocket.send(json.dumps({"type": "error", "message": "Name and room are required."}))
            return

        self.clients[websocket] = ClientState(name=name, room=room)
        self.rooms.setdefault(room, set()).add(websocket)
        log_event(f"Client joined: {name} (room={room}, peer={format_peer(websocket)})")

        await websocket.send(json.dumps({"type": "joined", "name": name, "room": room, "players": [name]}))
        await self.broadcast(room, {"type": "player_joined", "name": name})
        await self.send_room_snapshot(room)

    async def handle_leave(self, websocket: websockets.WebSocketServerProtocol) -> None:
        state = self.clients.pop(websocket, None)
        if not state:
            return
        room = state.room
        if room in self.rooms:
            self.rooms[room].discard(websocket)
            if not self.rooms[room]:
                self.rooms.pop(room, None)
        log_event(f"Client left: {state.name} (room={room}, peer={format_peer(websocket)})")
        await self.broadcast(room, {"type": "player_left", "name": state.name})
        await self.send_room_snapshot(room)

    async def handle_message(self, websocket: websockets.WebSocketServerProtocol, message: str) -> None:
        try:
            payload = json.loads(message)
        except json.JSONDecodeError:
            await websocket.send(json.dumps({"type": "error", "message": "Invalid JSON."}))
            return

        msg_type = payload.get("type")
        if msg_type == "join":
            await self.handle_join(websocket, payload)
            return
        if msg_type == "leave":
            await self.handle_leave(websocket)
            return
        if msg_type == "ping":
            await websocket.send(json.dumps({"type": "pong"}))
            return
        if msg_type == "chat":
            state = self.clients.get(websocket)
            if not state:
                await websocket.send(json.dumps({"type": "error", "message": "Join a room first."}))
                return
            text = str(payload.get("text", "")).strip()
            if text:
                await self.broadcast(
                    state.room,
                    {"type": "chat", "name": state.name, "text": text},
                )
            return

        await websocket.send(json.dumps({"type": "error", "message": "Unknown message type."}))

    async def handler(self, websocket: websockets.WebSocketServerProtocol) -> None:
        log_event(f"Client connected (peer={format_peer(websocket)})")
        try:
            async for message in websocket:
                await self.handle_message(websocket, message)
        finally:
            log_event(f"Client disconnected (peer={format_peer(websocket)})")
            await self.handle_leave(websocket)


async def run_server(host: str, port: int, on_started: Optional[Callable[[str, int], None]] = None) -> None:
    server = RoomServer()
    async with websockets.serve(server.handler, host, port, process_request=process_request):
        if on_started:
            on_started(host, port)
        log_event(f"Room server running on ws://{host}:{port}")
        await asyncio.Future()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Simple LAN room server for Flet clients.")
    parser.add_argument("--host", default="0.0.0.0", help="Bind address (use 0.0.0.0 for LAN)")
    parser.add_argument("--port", type=int, default=8765, help="Port to listen on")
    return parser.parse_args()
