import argparse
import asyncio
import os
import queue
import socket
import threading
import webbrowser

import flet as ft

from app.ui import main
from server.app import run_server


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Flet LAN Room Client")
    parser.add_argument("--web", action="store_true", help="Run in web browser")
    parser.add_argument("--host", default=None, help="Host to bind for web mode")
    parser.add_argument("--port", type=int, default=8550, help="Port to bind for web mode")
    parser.add_argument("--server-host", default="0.0.0.0", help="Host to bind for room server")
    parser.add_argument("--server-port", type=int, default=8765, help="Port to bind for room server")
    parser.add_argument("--no-server", action="store_true", help="Disable auto-starting room server")
    return parser.parse_args()


def start_server(host: str, port: int, status_queue: queue.SimpleQueue) -> None:
    def on_started(start_host: str, start_port: int) -> None:
        status_queue.put(f"started:ws://{start_host}:{start_port}")

    try:
        asyncio.run(run_server(host, port, on_started=on_started))
    except OSError as exc:
        if exc.errno == 48:
            status_queue.put("already_running")
        else:
            status_queue.put(f"error:{exc}")
    except Exception as exc:
        status_queue.put(f"error:{exc}")


def guess_lan_ip() -> str:
    ip = "127.0.0.1"
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            ip = sock.getsockname()[0]
    except OSError:
        try:
            ip = socket.gethostbyname(socket.gethostname())
        except OSError:
            pass
    return ip


if __name__ == "__main__":
    args = parse_args()
    server_status_queue = None
    if not args.no_server:
        server_status_queue = queue.SimpleQueue()
        thread = threading.Thread(
            target=start_server,
            args=(args.server_host, args.server_port, server_status_queue),
            daemon=True,
        )
        thread.start()

    view = ft.AppView.WEB_BROWSER if args.web else ft.AppView.FLET_APP

    bind_host = args.host or "127.0.0.1"
    open_host = "127.0.0.1" if bind_host in ("0.0.0.0", "::") else bind_host
    host_for_link = guess_lan_ip() if bind_host in ("0.0.0.0", "::") else bind_host

    server_host_for_url = args.server_host
    if server_host_for_url in ("0.0.0.0", "::"):
        # In web mode the Python backend runs locally, so prefer localhost by default.
        server_host_for_url = "127.0.0.1" if args.web else "127.0.0.1"

    web_url = f"http://{host_for_link}:{args.port}" if args.web else None
    server_url = f"ws://{server_host_for_url}:{args.server_port}"
    local_server_url = f"ws://127.0.0.1:{args.server_port}"
    lan_server_url = f"ws://{host_for_link}:{args.server_port}"

    if args.web:
        open_url = f"http://{open_host}:{args.port}"
        os.environ["FLET_DISPLAY_URL_PREFIX"] = open_url
        try:
            webbrowser.open(open_url)
        except Exception:
            pass

    ft.run(
        lambda page: main(
            page,
            web_url=web_url,
            server_url_default=server_url,
            local_server_url=local_server_url,
            lan_server_url=lan_server_url,
            server_status_queue=server_status_queue,
        ),
        view=view,
        host=bind_host,
        port=args.port,
    )
