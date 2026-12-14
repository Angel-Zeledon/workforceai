"""Tables of live notebook co-editing (migration ``0400a4b39118``).

``collab_updates`` is an append-only log of opaque CRDT updates per notebook, ordered by ``seq``.
Compaction replaces the prefix up to ``seq`` by one ``snapshot`` row (the full state a client had
applied up to there), so a late joiner reads one snapshot plus the few updates after it.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from pycaret_server.db.base import Base, TimestampMixin, UUIDMixin, _now


class CollabDoc(TimestampMixin, Base):
    """The live document of a notebook: where its update log stands."""

    __tablename__ = "collab_docs"

    notebook_id: Mapped[str] = mapped_column(
        ForeignKey("notebooks.id", ondelete="CASCADE"), primary_key=True
    )
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    #: Bumped when the log is reset (restore a version): clients drop what they hold for an older epoch.
    epoch: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    #: Next ``seq`` to hand out; ``1`` means the log is empty.
    next_seq: Mapped[int] = mapped_column(BigInteger, nullable=False, default=1)
    #: ``seq`` of the snapshot row, ``0`` when there is none.
    snapshot_seq: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    total_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)


class CollabUpdate(Base):
    __tablename__ = "collab_updates"

    notebook_id: Mapped[str] = mapped_column(
        ForeignKey("notebooks.id", ondelete="CASCADE"), primary_key=True
    )
    seq: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    #: ``update`` | ``snapshot``
    kind: Mapped[str] = mapped_column(String(8), nullable=False, default="update")
    data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class CollabComment(UUIDMixin, TimestampMixin, Base):
    """A comment on one cell of a notebook; ``parent_id`` makes it a reply in that thread."""

    __tablename__ = "collab_comments"
    __table_args__ = (Index("ix_collab_comments_nb_cell", "notebook_id", "cell_id"),)

    notebook_id: Mapped[str] = mapped_column(
        ForeignKey("notebooks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    #: The cell's own id (nbformat 4.5 ``id``); survives edits and moves of the cell.
    cell_id: Mapped[str] = mapped_column(String(64), nullable=False)
    parent_id: Mapped[str | None] = mapped_column(
        ForeignKey("collab_comments.id", ondelete="CASCADE"), nullable=True, index=True
    )
    body: Mapped[str] = mapped_column(Text, nullable=False)
    #: The first line of the cell when the thread started, so the thread stays readable if the cell changes.
    quote: Mapped[str | None] = mapped_column(String(200))
    mentions: Mapped[list | None] = mapped_column(JSON)
    author_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    edited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
