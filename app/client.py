import asyncio
import json
import time
from typing import Awaitable, Callable, Optional

import websockets

LogCallback = Callable[[str], Awaitable[None]]
PlayersCallback = Callable[[list[str]], Awaitable[None]]
DisconnectCallback = Callable[[], Awaitable[None]]


class RoomClient:
    def __init__(
        self,
        on_log: LogCallback,
        on_players: PlayersCallback,
        on_disconnect: DisconnectCallback,
        auto_reconnect: bool = True,
    ) -> None:
        self._on_log = on_log
        self._on_players = on_players
        self._on_disconnect = on_disconnect
        self._ws: Optional[websockets.WebSocketClientProtocol] = None
        self._recv_task: Optional[asyncio.Task] = None
        self._reconnect_task: Optional[asyncio.Task] = None
        self._keepalive_task: Optional[asyncio.Task] = None
        self._auto_reconnect = auto_reconnect
        self._manual_disconnect = False
        self._keepalive_interval = 15.0
        self._last_url: Optional[str] = None
        self._last_name: Optional[str] = None
        self._last_room: Optional[str] = None

    @property
    def connected(self) -> bool:
        return self._ws is not None

    async def connect(self, url: str, name: str, room: str) -> None:
        if self._ws:
            return
        await self._on_log(f"Connecting to {url} as {name} (room: {room})...")
        self._manual_disconnect = False
        self._last_url = url
        self._last_name = name
        self._last_room = room
        # Avoid system proxy interference; we manage keepalive ourselves.
        self._ws = await websockets.connect(url, proxy=None, ping_interval=None, ping_timeout=None)
        await self._ws.send(json.dumps({"type": "join", "name": name, "room": room}))
        self._recv_task = asyncio.create_task(self._receive_loop())
        if not self._keepalive_task or self._keepalive_task.done():
            self._keepalive_task = asyncio.create_task(self._keepalive_loop())

    async def disconnect(self) -> None:
        self._manual_disconnect = True
        if self._ws:
            try:
                await self._ws.send(json.dumps({"type": "leave"}))
            except Exception:
                pass
        await self._on_log("Disconnect requested by user.")
        await self._cleanup()

    async def send_chat(self, text: str) -> None:
        if not self._ws:
            await self._on_log("Not connected.")
            return
        await self._ws.send(json.dumps({"type": "chat", "text": text}))

    async def _keepalive_loop(self) -> None:
        while self._ws and not self._manual_disconnect:
            try:
                await self._ws.send(json.dumps({"type": "ping", "time": time.time()}))
            except Exception as exc:
                await self._on_log(f"Keepalive failed: {exc}")
                try:
                    await self._ws.close()
                except Exception:
                    pass
                return
            await asyncio.sleep(self._keepalive_interval)

    async def _reconnect_loop(self) -> None:
        if self._manual_disconnect:
            return
        if not self._auto_reconnect:
            return
        if not self._last_url or not self._last_name or not self._last_room:
            return

        await self._on_log("Connection lost. Reconnecting...")
        delay = 1.0
        while not self._manual_disconnect:
            try:
                await self.connect(self._last_url, self._last_name, self._last_room)
                await self._on_log("Reconnected.")
                return
            except Exception as exc:
                await self._on_log(f"Reconnect failed: {exc}")
            await asyncio.sleep(delay)
            delay = min(delay * 1.5, 10.0)

    async def _cleanup(self) -> None:
        if self._recv_task:
            self._recv_task.cancel()
            self._recv_task = None
        if self._reconnect_task:
            self._reconnect_task.cancel()
            self._reconnect_task = None
        if self._keepalive_task:
            self._keepalive_task.cancel()
            self._keepalive_task = None
        if self._ws:
            try:
                await self._ws.close()
            except Exception:
                pass
            self._ws = None

    async def _receive_loop(self) -> None:
        ws = self._ws
        if ws is None:
            return
        closed_normally = False
        try:
            async for message in ws:
                await self._handle_message(message)
            closed_normally = True
        except websockets.ConnectionClosed as exc:
            await self._on_log(f"Disconnected from server (code={exc.code}, reason={exc.reason}).")
        except Exception as exc:
            await self._on_log(f"Connection error: {exc}")
        finally:
            if closed_normally and not self._manual_disconnect:
                await self._on_log("Connection closed by server.")
            await self._cleanup()
            await self._on_disconnect()
            if not self._manual_disconnect and self._auto_reconnect:
                if not self._reconnect_task or self._reconnect_task.done():
                    self._reconnect_task = asyncio.create_task(self._reconnect_loop())

    async def _handle_message(self, message: str) -> None:
        try:
            payload = json.loads(message)
        except json.JSONDecodeError:
            await self._on_log(f"Invalid message: {message}")
            return

        msg_type = payload.get("type")
        if msg_type == "joined":
            await self._on_log(
                f"Joined room '{payload.get('room')}' as {payload.get('name')}."
            )
            await self._on_players(payload.get("players", []))
        elif msg_type == "player_joined":
            await self._on_log(f"{payload.get('name')} joined.")
        elif msg_type == "player_left":
            await self._on_log(f"{payload.get('name')} left.")
        elif msg_type == "room_snapshot":
            await self._on_players(payload.get("players", []))
        elif msg_type == "chat":
            await self._on_log(f"{payload.get('name')}: {payload.get('text')}")
        elif msg_type == "error":
            await self._on_log(f"Error: {payload.get('message')}")
        elif msg_type == "pong":
            return
        else:
            await self._on_log(f"Server: {payload}")
