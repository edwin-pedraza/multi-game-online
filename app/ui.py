import asyncio
import queue
import time
from urllib.parse import urlparse

import flet as ft

from app.client import RoomClient


def main(
    page: ft.Page,
    web_url: str | None = None,
    server_url_default: str | None = None,
    local_server_url: str | None = None,
    lan_server_url: str | None = None,
    server_status_queue: queue.SimpleQueue | None = None,
) -> None:
    page.title = "Flet LAN Room Client"
    page.padding = 20
    page.window_width = 920
    page.window_height = 640

    server_url_value = server_url_default or "ws://127.0.0.1:8765"
    server_url = ft.TextField(label="Server URL", value=server_url_value, expand=True)
    server_status = ft.Text("Server: starting...") if server_status_queue else None
    status_text = ft.Text("Status: idle")
    username = ft.TextField(label="Username", value="player1", width=220)
    room_name = ft.TextField(label="Room", value="room1", width=220)
    connect_btn = ft.ElevatedButton("Connect")
    disconnect_btn = ft.ElevatedButton("Disconnect", disabled=True)

    chat_input = ft.TextField(label="Message", expand=True)
    send_btn = ft.ElevatedButton("Send", disabled=True)

    log_view = ft.ListView(expand=True, spacing=6, auto_scroll=True)
    players_view = ft.ListView(expand=True, spacing=4)

    async def add_log(text: str) -> None:
        timestamp = ft.Text(value=time.strftime("%H:%M:%S"), size=12)
        message = ft.Text(text)
        log_view.controls.append(ft.Row([timestamp, message], spacing=8))
        page.update()

    async def set_players(players: list[str]) -> None:
        players_view.controls = [ft.Text(name) for name in players]
        page.update()

    async def on_disconnect() -> None:
        connect_btn.disabled = False
        disconnect_btn.disabled = True
        send_btn.disabled = True
        status_text.value = "Status: disconnected"
        await add_log("Disconnected.")
        page.update()

    client = RoomClient(add_log, set_players, on_disconnect)

    async def connect_click_async(_: ft.ControlEvent | None = None) -> None:
        if client.connected:
            return

        url = server_url.value.strip()
        name = username.value.strip()
        room = room_name.value.strip()
        if not url:
            await add_log("Server URL is required.")
            return
        if not name:
            await add_log("Username is required.")
            return
        if not room:
            await add_log("Room name is required.")
            return

        if not url.startswith(("ws://", "wss://")):
            url = f"ws://{url}"
            server_url.value = url

        parsed = urlparse(url)
        if parsed.scheme not in ("ws", "wss"):
            await add_log("Server URL must start with ws:// or wss://.")
            return
        if parsed.hostname == "0.0.0.0":
            await add_log("Server URL cannot use 0.0.0.0. Use your LAN IP or 127.0.0.1.")
            return
        if not parsed.hostname or not parsed.port:
            await add_log("Server URL must include host and port (e.g. ws://127.0.0.1:8765).")
            return

        status_text.value = "Status: connecting..."
        page.update()

        try:
            await client.connect(url, name, room)
        except Exception as exc:
            await add_log(f"Could not connect: {exc}")
            status_text.value = "Status: error"
            page.update()
            return

        connect_btn.disabled = True
        disconnect_btn.disabled = False
        send_btn.disabled = False
        status_text.value = "Status: connected"
        page.update()

    async def disconnect_click_async(_: ft.ControlEvent | None = None) -> None:
        await client.disconnect()

    async def send_click_async(_: ft.ControlEvent | None = None) -> None:
        text = chat_input.value.strip()
        if not text:
            return
        chat_input.value = ""
        page.update()
        await client.send_chat(text)

    connect_btn.on_click = lambda e: page.run_task(connect_click_async, e)
    disconnect_btn.on_click = lambda e: page.run_task(disconnect_click_async, e)
    send_btn.on_click = lambda e: page.run_task(send_click_async, e)
    chat_input.on_submit = lambda e: page.run_task(send_click_async, e)

    controls = [
        ft.Row([server_url, connect_btn, disconnect_btn], spacing=10),
        ft.Row([server_status, status_text], spacing=20) if server_status else ft.Row([status_text]),
        ft.Row([username, room_name], spacing=10),
        ft.Row([chat_input, send_btn], spacing=10),
        ft.Divider(),
        ft.Row(
            [
                ft.Container(
                    content=ft.Column(
                        [ft.Text("Logs", weight=ft.FontWeight.BOLD), log_view],
                        expand=True,
                    ),
                    expand=True,
                ),
                ft.Container(
                    content=ft.Column(
                        [ft.Text("Players", weight=ft.FontWeight.BOLD), players_view],
                        expand=True,
                    ),
                    width=220,
                ),
            ],
            expand=True,
        ),
    ]

    if web_url:
        link_field = ft.TextField(label="Web Link", value=web_url, read_only=True, expand=True)
        open_link_btn = ft.ElevatedButton("Open Link")
        help_text = ft.Text(
            "Web: open the Web Link in your browser. Use Local when server runs on this machine."
        )
        local_hint = ft.Text(f"Local WS: {local_server_url}") if local_server_url else None
        lan_hint = ft.Text(f"LAN WS: {lan_server_url}") if lan_server_url else None
        use_local_btn = ft.ElevatedButton("Use Local")
        use_lan_btn = ft.ElevatedButton("Use LAN")

        def open_link(_: ft.ControlEvent) -> None:
            page.launch_url(web_url)

        open_link_btn.on_click = open_link
        controls.insert(1, ft.Row([link_field, open_link_btn], spacing=10))
        controls.insert(2, help_text)
        if local_server_url or lan_server_url:
            if local_server_url:
                use_local_btn.on_click = lambda _: setattr(server_url, "value", local_server_url) or page.update()
            if lan_server_url:
                use_lan_btn.on_click = lambda _: setattr(server_url, "value", lan_server_url) or page.update()
            hint_controls = [control for control in [local_hint, lan_hint] if control is not None]
            controls.insert(3, ft.Row([use_local_btn, use_lan_btn], spacing=10))
            if hint_controls:
                controls.insert(4, ft.Column(hint_controls, spacing=4))

    page.add(*[control for control in controls if control is not None])

    if server_status_queue and server_status:
        async def watch_server_status() -> None:
            while True:
                updated = False
                while True:
                    try:
                        message = server_status_queue.get_nowait()
                    except Exception:
                        break
                    updated = True
                    if message.startswith("started:"):
                        started_url = message[len("started:"):]
                        server_status.value = f"Server: {started_url}"
                        await add_log(f"Server started at {started_url}")
                    elif message == "already_running":
                        server_status.value = "Server: already running"
                        await add_log("Server already running on this port.")
                    elif message.startswith("error:"):
                        error_text = message[len("error:"):]
                        server_status.value = f"Server error: {error_text}"
                        await add_log(server_status.value)
                if updated:
                    page.update()
                await asyncio.sleep(0.5)

        page.run_task(watch_server_status)

    if not web_url:
        def handle_page_disconnect(_: ft.ControlEvent) -> None:
            try:
                page.run_task(client.disconnect)
            except Exception:
                # Session may already be closed in web mode.
                pass

        page.on_disconnect = handle_page_disconnect
