"""A minimal WebSocket (RFC 6455) client and frame codec on the standard library.

Only what ``mymlflow ssh-proxy`` needs: connect over ``ws://`` / ``wss://``, send and
receive binary frames, answer pings, close. The same class runs the server side of a
socket (``client=False``) so tests can talk to it without a third-party package.
"""

from __future__ import annotations

import base64
import hashlib
import os
import socket
import ssl
import struct
from typing import Any
from urllib.parse import urlsplit

GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_FRAME = 16 * 1024 * 1024


class WebSocketError(OSError):
    """The handshake was refused or the peer broke the protocol."""


class WebSocket:
    def __init__(self, sock: socket.socket, *, client: bool = True, leftover: bytes = b"") -> None:
        self.sock = sock
        self.client = client
        self._buf = bytearray(leftover)
        self.closed = False

    # ------------------------------------------------------------ connect

    @classmethod
    def connect(cls, url: str, *, headers: dict[str, str] | None = None, timeout: float = 15.0,
                ssl_context: ssl.SSLContext | None = None) -> WebSocket:
        u = urlsplit(url)
        if u.scheme not in ("ws", "wss"):
            raise WebSocketError("the address must start with ws:// or wss://")
        port = u.port or (443 if u.scheme == "wss" else 80)
        raw = socket.create_connection((u.hostname or "", port), timeout=timeout)
        sock: socket.socket = raw
        if u.scheme == "wss":
            ctx = ssl_context or ssl.create_default_context()
            sock = ctx.wrap_socket(raw, server_hostname=u.hostname)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        path = (u.path or "/") + (f"?{u.query}" if u.query else "")
        lines = [f"GET {path} HTTP/1.1", f"Host: {u.netloc}", "Upgrade: websocket", "Connection: Upgrade",
                 f"Sec-WebSocket-Key: {key}", "Sec-WebSocket-Version: 13"]
        lines += [f"{k}: {v}" for k, v in (headers or {}).items() if "\r" not in v + k and "\n" not in v + k]
        sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode("latin-1"))
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = sock.recv(4096)
            if not chunk:
                raise WebSocketError("the server closed the connection during the handshake")
            head += chunk
            if len(head) > 65536:
                raise WebSocketError("the handshake answer is too large")
        text, _, rest = head.partition(b"\r\n\r\n")
        status_line, *hdr_lines = text.decode("latin-1").split("\r\n")
        parts = status_line.split(" ", 2)
        if len(parts) < 2 or parts[1] != "101":
            sock.close()
            raise WebSocketError(f"the server refused the connection ({status_line.strip()[:80]})")
        hdrs = {k.strip().lower(): v.strip() for k, _, v in (h.partition(":") for h in hdr_lines)}
        want = base64.b64encode(hashlib.sha1(key.encode("ascii") + GUID).digest()).decode("ascii")  # noqa: S324
        if hdrs.get("sec-websocket-accept") != want:
            sock.close()
            raise WebSocketError("the server did not complete the WebSocket handshake")
        sock.settimeout(None)
        return cls(sock, client=True, leftover=rest)

    # ------------------------------------------------------------- frames

    def _read(self, n: int) -> bytes:
        while len(self._buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise WebSocketError("connection closed")
            self._buf += chunk
        out = bytes(self._buf[:n])
        del self._buf[:n]
        return out

    def send(self, data: bytes, opcode: int = 2) -> None:
        mask_bit = 0x80 if self.client else 0
        n = len(data)
        head = bytes([0x80 | opcode])
        if n < 126:
            head += bytes([mask_bit | n])
        elif n < 65536:
            head += bytes([mask_bit | 126]) + struct.pack(">H", n)
        else:
            head += bytes([mask_bit | 127]) + struct.pack(">Q", n)
        if self.client:
            key = os.urandom(4)
            body = bytes(b ^ key[i % 4] for i, b in enumerate(data)) if n < 4096 else _mask(data, key)
            self.sock.sendall(head + key + body)
        else:
            self.sock.sendall(head + data)

    def recv(self) -> bytes | None:
        """The next message (text or binary, fragments joined); ``None`` once the peer closed."""
        message = bytearray()
        while True:
            b1, b2 = self._read(2)
            fin, opcode = bool(b1 & 0x80), b1 & 0x0F
            n = b2 & 0x7F
            if n == 126:
                (n,) = struct.unpack(">H", self._read(2))
            elif n == 127:
                (n,) = struct.unpack(">Q", self._read(8))
            if n > MAX_FRAME:
                raise WebSocketError("frame too large")
            key = self._read(4) if b2 & 0x80 else None
            payload = self._read(n)
            if key:
                payload = _mask(payload, key)
            if opcode == 0x8:
                self.closed = True
                try:
                    self.send(payload[:2], 0x8)
                except OSError:
                    pass
                return None
            if opcode == 0x9:
                self.send(payload, 0xA)
                continue
            if opcode == 0xA:
                continue
            message += payload
            if len(message) > MAX_FRAME:
                raise WebSocketError("message too large")
            if fin:
                return bytes(message)

    def close(self, code: int = 1000) -> None:
        if not self.closed:
            self.closed = True
            try:
                self.send(struct.pack(">H", code), 0x8)
            except OSError:
                pass
        try:
            self.sock.close()
        except OSError:
            pass


def _mask(data: bytes, key: bytes) -> bytes:
    if not data:
        return b""
    n = len(data)
    big = int.from_bytes(data, "big") ^ int.from_bytes((key * (n // 4 + 1))[:n], "big")
    return big.to_bytes(n, "big")


def accept(sock: socket.socket) -> tuple[WebSocket, dict[str, Any]]:
    """Server side of the handshake (used by tests); returns the socket and ``{path, headers}``."""
    head = b""
    while b"\r\n\r\n" not in head:
        chunk = sock.recv(4096)
        if not chunk:
            raise WebSocketError("closed")
        head += chunk
    text, _, rest = head.partition(b"\r\n\r\n")
    first, *hdr_lines = text.decode("latin-1").split("\r\n")
    hdrs = {k.strip().lower(): v.strip() for k, _, v in (h.partition(":") for h in hdr_lines)}
    key = hdrs["sec-websocket-key"]
    acc = base64.b64encode(hashlib.sha1(key.encode("ascii") + GUID).digest()).decode("ascii")  # noqa: S324
    sock.sendall(
        ("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
         f"Sec-WebSocket-Accept: {acc}\r\n\r\n").encode("latin-1")
    )
    return WebSocket(sock, client=False, leftover=rest), {"path": first.split(" ")[1], "headers": hdrs}
