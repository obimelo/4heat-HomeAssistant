"""Shared socket and reply helpers for 4Heat's local protocol."""

import socket
from time import monotonic, sleep

from .const import COMMAND_EXCHANGE_TIMEOUT, SOCKET_BUFFER, SOCKET_TIMEOUT, TCP_PORT


def _remaining_timeout(deadline: float) -> float:
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise TimeoutError("4Heat exchange timed out")
    return remaining


def exchange(host: str, payload: bytes, *, exchange_timeout: float | None = None) -> str:
    """Perform one blocking TCP exchange; callers must use an executor."""
    deadline = None
    connect_timeout = SOCKET_TIMEOUT
    if exchange_timeout is not None:
        deadline = monotonic() + exchange_timeout
        # Resolve before opening a socket. DNS itself has no socket timeout.
        host = socket.gethostbyname(host)
        connect_timeout = _remaining_timeout(deadline)

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(connect_timeout)
        sock.connect((host, TCP_PORT))
        if deadline is not None:
            sock.settimeout(_remaining_timeout(deadline))
        sock.sendall(payload)
        if deadline is not None:
            sock.settimeout(_remaining_timeout(deadline))
        return sock.recv(SOCKET_BUFFER).decode()


def command_exchange(host: str, payload: bytes) -> str:
    """Send once, retrying only if the initial TCP connection fails."""
    started = monotonic()
    deadline = started + COMMAND_EXCHANGE_TIMEOUT
    address = (socket.gethostbyname(host), TCP_PORT)
    connection_error = None
    for connect_at, connect_until in ((0, 1.5), (3, 4.5)):
        if (wait := started + connect_at - monotonic()) > 0:
            sleep(wait)
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.settimeout(_remaining_timeout(started + connect_until))
                sock.connect(address)
            except OSError as err:
                connection_error = err
                continue

            sleep(0.5)
            sock.settimeout(_remaining_timeout(deadline))
            sock.sendall(payload)
            sock.settimeout(_remaining_timeout(deadline))
            return sock.recv(SOCKET_BUFFER).decode()
    raise TimeoutError("Could not connect to 4Heat within 4.5 seconds") from connection_error


def reply_tokens(reply: str) -> list[str]:
    """Split the module's bracketed, comma-separated reply."""
    return [
        token.strip()
        for token in reply.replace("[", "").replace("]", "").replace('"', "").split(",")
    ]


def is_reading_token(token: str) -> bool:
    """Check for a marker, five-digit ID and integer value."""
    if len(token) < 8 or not token[0].isascii() or not token[0].isalpha():
        return False
    reading_id = token[1:6]
    if not reading_id.isascii() or not reading_id.isdigit():
        return False
    try:
        int(token[7:])
    except ValueError:
        return False
    return True
