"""Tables of the per-user UI state (own namespace, additive migration ``a916cc235fe8``)."""

from __future__ import annotations

from sqlalchemy import JSON, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from pycaret_server.db.base import Base, TimestampMixin, UUIDMixin


class UserUiState(UUIDMixin, TimestampMixin, Base):
    """One person's own shell state, by key (``ui.persona``, ``ui.recents``, ...).

    Account-wide (not per project, unlike ``user_project_states``) so the
    persona preset and "continue where you left off" follow the person across
    devices. Only the keys in ``api/ui_state.py`` are accepted.
    """

    __tablename__ = "user_ui_states"
    __table_args__ = (UniqueConstraint("user_id", "key", name="uq_user_ui_state"),)

    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    key: Mapped[str] = mapped_column(String(40), nullable=False)
    value: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
