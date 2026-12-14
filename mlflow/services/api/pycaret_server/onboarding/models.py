"""Table of one person's guided-start state, per workspace and persona.

Progress itself is never stored: a step is done when the workspace holds what it
asks for. Only what the person decided is kept (steps skipped, tours seen, the card
dismissed) plus a record of the sample pack they loaded.
"""

from __future__ import annotations

from sqlalchemy import JSON, Boolean, ForeignKey, String, UniqueConstraint, false
from sqlalchemy.orm import Mapped, mapped_column

from pycaret_server.db.base import Base, TimestampMixin, UUIDMixin


class OnboardingState(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "onboarding_states"
    __table_args__ = (
        UniqueConstraint("user_id", "workspace_id", "persona", name="uq_onboarding_state"),
    )

    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    persona: Mapped[str] = mapped_column(String(8), nullable=False)
    dismissed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    #: Step keys the person marked "not for me".
    skipped: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    #: ``{tour_id: "done" | "dismissed"}``.
    tours: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    #: ``{"at": iso, "items": [...]}`` of the last sample pack this person loaded, or null.
    sample_pack: Mapped[dict | None] = mapped_column(JSON)
