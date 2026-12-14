"""The relay: one room per notebook, authenticated sockets, ordered updates, presence.

Rooms live in this process. With more than one API worker, two people on the same notebook could
land in different rooms, so a deployment that turns co-editing on runs a single API worker (the
status route reports it). The log in the database is shared either way, so a reconnect always
catches up from the truth.

Concurrency: all updates of a room go through ``room.lock``; inside it the update is stored (which
assigns ``seq``) and forwarded to every peer, so each peer sees the same order and ``seq`` N means
"you have applied everything up to N".
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from pycaret_server.collab import access, limits, protocol, store
from pycaret_server.collab.protocol import FrameError
from pycaret_server.config import get_settings
from pycaret_server.db import Notebook, User, get_session
from pycaret_server.errors import ApiError
from pycaret_server.notebooks import tickets

log = logging.getLogger(__name__)

PURPOSE = "collab"
HELLO_TIMEOUT = 10.0
SEND_TIMEOUT = 5.0
PRESENCE_MIN_GAP = 0.04
#: Close codes (application range): the client reconnects on ``CLOSE_RESET`` and stops on the rest.
CLOSE_RESET = 4205
CLOSE_UNAUTHORISED = 4401
CLOSE_FORBIDDEN = 4403
CLOSE_FULL = 4429
CLOSE_DISABLED = 4404


@dataclass(eq=False)
class Peer:
    ws: WebSocket
    conn: str
    user_id: str
    name: str
    color: str
    role: str
    joined: float = field(default_factory=time.monotonic)
    presence: dict[str, Any] | None = None
    last_presence: float = 0.0
    dead: bool = False

    def public(self) -> dict[str, Any]:
        return {
            "conn": self.conn,
            "user": {"id": self.user_id, "name": self.name},
            "color": self.color,
            "role": self.role,
            "p": self.presence,
        }


@dataclass(eq=False)
class Room:
    notebook_id: str
    workspace_id: str
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    peers: dict[str, Peer] = field(default_factory=dict)
    seeder: str | None = None
    compact_hint_until: float = 0.0

    def leader(self) -> str | None:
        eds = [p for p in self.peers.values() if p.role == access.EDITOR]
        return min(eds, key=lambda p: p.joined).conn if eds else None

    def editors(self) -> int:
        return sum(1 for p in self.peers.values() if p.role == access.EDITOR)


class Hub:
    def __init__(self) -> None:
        self.rooms: dict[str, Room] = {}
        self.loop: asyncio.AbstractEventLoop | None = None
        self._counter = 0

    # ------------------------------------------------------------ plumbing

    def reset(self) -> None:
        self.rooms.clear()
        self.loop = None

    def stats(self) -> dict[str, int]:
        return {"rooms": len(self.rooms), "peers": sum(len(r.peers) for r in self.rooms.values())}

    def peers_of(self, notebook_id: str) -> list[dict[str, Any]]:
        room = self.rooms.get(notebook_id)
        return [p.public() for p in room.peers.values()] if room else []

    def _conn_id(self) -> str:
        self._counter += 1
        return f"c{self._counter}-{int(time.time()) % 100000}"

    async def _send(self, peer: Peer, frame: dict[str, Any]) -> None:
        if peer.dead:
            return
        try:
            await asyncio.wait_for(peer.ws.send_text(protocol.dump(frame)), SEND_TIMEOUT)
        except Exception:  # noqa: BLE001  a slow or closed socket must never stall the room
            peer.dead = True
            try:
                await peer.ws.close(code=1011)
            except Exception:  # noqa: BLE001
                pass

    async def _broadcast(self, room: Room, frame: dict[str, Any], *, skip: str | None = None) -> None:
        for p in list(room.peers.values()):
            if p.conn != skip:
                await self._send(p, frame)

    # --------------------------------------------------- calls from sync code

    def notify(self, notebook_id: str, frame: dict[str, Any]) -> None:
        """Tell a room something happened (called from a sync route thread; a no-op without a room)."""
        room = self.rooms.get(notebook_id)
        loop = self.loop
        if room is None or loop is None or loop.is_closed():
            return
        asyncio.run_coroutine_threadsafe(self._broadcast(room, frame), loop)

    def kick_all(self, notebook_id: str, code: int = CLOSE_RESET) -> None:
        """Close every socket of a room (the log was reset): clients reconnect and start over."""
        room = self.rooms.get(notebook_id)
        loop = self.loop
        if room is None or loop is None or loop.is_closed():
            return

        async def _go() -> None:
            for p in list(room.peers.values()):
                try:
                    await p.ws.close(code=code)
                except Exception:  # noqa: BLE001
                    pass

        asyncio.run_coroutine_threadsafe(_go(), loop)

    # ------------------------------------------------------- db work (threads)

    @staticmethod
    def _admit(user_id: str, notebook_id: str, since: int, epoch: int | None) -> dict[str, Any]:
        db = get_session()
        try:
            user = db.get(User, user_id)
            nb = db.get(Notebook, notebook_id)
            if user is None or nb is None or not user.is_active:
                raise ApiError(404, "notebook_not_found", "notebook not found")
            role = access.level(db, user, nb)
            if role is None:
                raise ApiError(404, "notebook_not_found", "notebook not found")
            doc = store.get_doc(db, notebook_id)
            if doc is None and role == access.EDITOR:
                doc = store.open_doc(db, nb)
            if doc is None:
                state = store.State(epoch=1, head=0)
                empty = True
            else:
                state = store.read(db, doc, since=since, epoch=epoch)
                empty = store.is_empty(doc)
            db.commit()
            return {
                "user_id": user.id,
                "name": user.display_name or user.email.split("@")[0],
                "role": role,
                "workspace_id": nb.workspace_id,
                "state": state,
                "empty": empty,
                "max_editors": limits.max_editors(db, nb.workspace_id),
            }
        finally:
            db.close()

    @staticmethod
    def _append(notebook_id: str, data: bytes, user_id: str) -> tuple[int, int, int]:
        db = get_session()
        try:
            doc = store.get_doc(db, notebook_id)
            if doc is None:
                raise ApiError(404, "notebook_not_found", "notebook not found")
            seq = store.append(db, doc, data, user_id)
            n = store.log_length(db, doc) if seq % 25 == 0 else 0
            snap = int(doc.snapshot_seq)
            db.commit()
            return seq, snap, n
        finally:
            db.close()

    @staticmethod
    def _compact(notebook_id: str, upto: int, data: bytes, user_id: str) -> bool:
        db = get_session()
        try:
            doc = store.get_doc(db, notebook_id)
            if doc is None:
                return False
            ok = store.compact(db, doc, upto=upto, data=data, user_id=user_id)
            db.commit()
            return ok
        finally:
            db.close()

    @staticmethod
    def _role_now(user_id: str, notebook_id: str) -> str | None:
        db = get_session()
        try:
            user = db.get(User, user_id)
            nb = db.get(Notebook, notebook_id)
            if user is None or nb is None:
                return None
            return access.level(db, user, nb)
        finally:
            db.close()

    # ------------------------------------------------------------- the socket

    async def _fail(self, ws: WebSocket, code: str, message: str, close: int) -> None:
        try:
            await ws.send_text(protocol.dump({"t": "error", "code": code, "message": message, "fatal": True}))
            await ws.close(code=close)
        except Exception:  # noqa: BLE001
            pass

    async def serve(self, ws: WebSocket, notebook_id: str) -> None:
        settings = get_settings()
        self.loop = asyncio.get_running_loop()
        await ws.accept()
        if not settings.collab_enabled:
            await self._fail(ws, "collab_disabled", "live co-editing is switched off on this install", CLOSE_DISABLED)
            return
        max_bytes = settings.collab_max_frame_bytes
        try:
            raw = await asyncio.wait_for(ws.receive_text(), HELLO_TIMEOUT)
            hello = protocol.parse(raw, max_bytes)
            if hello["t"] != "hello":
                raise FrameError("collab_bad_frame")
        except (FrameError, asyncio.TimeoutError, WebSocketDisconnect, RuntimeError):
            await self._fail(ws, "collab_bad_frame", "the first frame must be hello", CLOSE_UNAUTHORISED)
            return
        user_id = tickets.verify_ticket(str(hello.get("ticket") or ""), notebook_id, PURPOSE)
        if user_id is None:
            await self._fail(ws, "collab_ticket_invalid", "the co-editing ticket is missing or expired", CLOSE_UNAUTHORISED)
            return
        since = hello.get("since")
        epoch = hello.get("epoch")
        try:
            admitted = await run_in_threadpool(
                self._admit,
                user_id,
                notebook_id,
                since if isinstance(since, int) and not isinstance(since, bool) else 0,
                epoch if isinstance(epoch, int) and not isinstance(epoch, bool) else None,
            )
        except ApiError as exc:
            code = getattr(exc, "code", "collab_forbidden")
            await self._fail(ws, str(code), str(exc.detail), CLOSE_FORBIDDEN)
            return

        room = self.rooms.get(notebook_id)
        if room is None:
            if len(self.rooms) >= settings.collab_max_rooms:
                await self._fail(ws, "collab_rooms_full", "too many notebooks are open for co-editing right now", CLOSE_FULL)
                return
            room = self.rooms[notebook_id] = Room(notebook_id, admitted["workspace_id"])
        role = admitted["role"]
        capped = False
        async with room.lock:
            if len(room.peers) >= settings.collab_max_peers_per_room:
                await self._fail(ws, "collab_room_full", "this notebook already has the most people it allows", CLOSE_FULL)
                return
            if role == access.EDITOR and room.editors() >= admitted["max_editors"]:
                role, capped = access.VIEWER, True
            peer = Peer(
                ws=ws, conn=self._conn_id(), user_id=admitted["user_id"], name=admitted["name"],
                color=protocol.color_for(admitted["user_id"]), role=role,
            )
            seed = bool(admitted["empty"] and role == access.EDITOR and room.seeder is None)
            if seed:
                room.seeder = peer.conn
            room.peers[peer.conn] = peer
            state: store.State = admitted["state"]
            await self._send(
                peer,
                {
                    "t": "ready",
                    "you": {**peer.public(), "capped": capped},
                    "epoch": state.epoch,
                    "reset": state.reset,
                    "seq": state.head,
                    "snapshot": (
                        {"seq": state.snapshot[0], "u": protocol.encode_bytes(state.snapshot[1])}
                        if state.snapshot
                        else None
                    ),
                    "updates": [
                        {"seq": s, "u": protocol.encode_bytes(d), "by": by} for s, d, by in state.updates
                    ],
                    "peers": [p.public() for p in room.peers.values() if p.conn != peer.conn],
                    "seed": seed,
                    "leader": room.leader(),
                    "limits": {"max_frame_bytes": max_bytes, "compact_after": settings.collab_compact_after},
                },
            )
            await self._broadcast(room, {"t": "join", "peer": peer.public(), "leader": room.leader()}, skip=peer.conn)

        recheck = asyncio.create_task(self._recheck_loop(room, peer))
        try:
            await self._receive_loop(room, peer, max_bytes)
        except WebSocketDisconnect:
            pass
        except Exception:  # noqa: BLE001
            log.exception("collab socket failed")
        finally:
            recheck.cancel()
            await self._leave(room, peer)

    async def _leave(self, room: Room, peer: Peer) -> None:
        async with room.lock:
            room.peers.pop(peer.conn, None)
            if room.seeder == peer.conn:
                room.seeder = None
            await self._broadcast(room, {"t": "leave", "peer": peer.conn, "leader": room.leader()})
            if not room.peers and self.rooms.get(room.notebook_id) is room:
                del self.rooms[room.notebook_id]
        try:
            await peer.ws.close()
        except Exception:  # noqa: BLE001
            pass

    async def _recheck_loop(self, room: Room, peer: Peer) -> None:
        every = get_settings().collab_recheck_seconds
        try:
            while True:
                await asyncio.sleep(every)
                role = await run_in_threadpool(self._role_now, peer.user_id, room.notebook_id)
                if role is None:
                    await self._send(
                        peer, {"t": "error", "code": "collab_access_revoked", "message": "access removed", "fatal": True}
                    )
                    await peer.ws.close(code=CLOSE_FORBIDDEN)
                    return
                if role != peer.role and not (role == access.EDITOR and peer.role == access.VIEWER):
                    # Only ever lowered here; a viewer who gained edit rights reconnects to take the slot.
                    peer.role = role
                    await self._send(peer, {"t": "role", "role": role})
                    await self._broadcast(room, {"t": "join", "peer": peer.public(), "leader": room.leader()}, skip=peer.conn)
        except asyncio.CancelledError:
            return
        except Exception:  # noqa: BLE001
            log.exception("collab recheck failed")

    async def _receive_loop(self, room: Room, peer: Peer, max_bytes: int) -> None:
        settings = get_settings()
        while True:
            text = await peer.ws.receive_text()
            try:
                frame = protocol.parse(text, max_bytes)
                kind = frame["t"]
                if kind == "ping":
                    await self._send(peer, {"t": "pong"})
                elif kind == "presence":
                    now = time.monotonic()
                    if now - peer.last_presence < PRESENCE_MIN_GAP:
                        continue
                    peer.last_presence = now
                    peer.presence = protocol.clean_presence(frame.get("p"))
                    await self._broadcast(room, {"t": "presence", "conn": peer.conn, "p": peer.presence}, skip=peer.conn)
                elif kind == "update":
                    self._need_editor(peer)
                    data = protocol.decode_bytes(frame.get("u"), max_bytes)
                    await self._on_update(room, peer, data, settings.collab_compact_after)
                elif kind == "compact":
                    self._need_editor(peer)
                    upto = frame.get("upto")
                    if not isinstance(upto, int) or isinstance(upto, bool):
                        raise FrameError("collab_bad_frame")
                    data = protocol.decode_bytes(frame.get("u"), max_bytes)
                    async with room.lock:
                        await run_in_threadpool(self._compact, room.notebook_id, upto, data, peer.user_id)
                        room.compact_hint_until = 0.0
                elif kind == "hello":
                    raise FrameError("collab_bad_frame")
            except FrameError as exc:
                await self._send(peer, {"t": "error", "code": exc.code, "message": exc.code, "fatal": False})
            except ApiError as exc:
                await self._send(
                    peer,
                    {"t": "error", "code": getattr(exc, "code", "collab_error"), "message": str(exc.detail), "fatal": False},
                )

    @staticmethod
    def _need_editor(peer: Peer) -> None:
        if peer.role != access.EDITOR:
            raise ApiError(403, "collab_read_only", "you can read this notebook but not edit it")

    async def _on_update(self, room: Room, peer: Peer, data: bytes, compact_after: int) -> None:
        async with room.lock:
            seq, snap, _n = await run_in_threadpool(self._append, room.notebook_id, data, peer.user_id)
            if room.seeder == peer.conn:
                room.seeder = None
            await self._broadcast(
                room, {"t": "update", "seq": seq, "u": protocol.encode_bytes(data), "by": peer.conn}, skip=peer.conn
            )
            hint = False
            now = time.monotonic()
            if seq - snap >= compact_after and now >= room.compact_hint_until:
                room.compact_hint_until = now + 30.0
                hint = True
            await self._send(peer, {"t": "ack", "seq": seq, **({"compact": True} if hint else {})})


hub = Hub()
