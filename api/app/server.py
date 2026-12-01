import socket
from contextlib import ExitStack

import uvicorn

from .config import ADMIN_PORT, INGESTION_PORT


def serve() -> None:
    # One Uvicorn process shares the application lifecycle and limits between
    # separate private administration and public ingestion sockets.
    config = uvicorn.Config("app.main:app", access_log=False, proxy_headers=False)
    with ExitStack() as stack:
        listeners = []
        for port in (ADMIN_PORT, INGESTION_PORT):
            listener = stack.enter_context(socket.socket())
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind(("0.0.0.0", port))
            listeners.append(listener)
        uvicorn.Server(config).run(sockets=listeners)


if __name__ == "__main__":
    serve()
