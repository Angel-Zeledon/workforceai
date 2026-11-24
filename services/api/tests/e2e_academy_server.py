"""Throwaway academy API for the browser walk (apps/learn/e2e/certification.mjs).

A fresh SQLite database, mails kept in memory instead of sent, and three extra
routes the walk needs: the mails, the right answers of an attempt (the browser
never gets them) and "let this attempt's time run out". Never part of the app.

    python services/api/tests/e2e_academy_server.py 8111 http://localhost:3022
"""

from __future__ import annotations

import os
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

port, origin = int(sys.argv[1]), sys.argv[2]
tmp = Path(tempfile.mkdtemp(prefix="academy-e2e-"))
os.environ.update(
    PYCARET_DATABASE_URL=f"sqlite:///{tmp / 'academy.db'}",
    PYCARET_JWT_SECRET="e2e-secret-only-0123456789abcdef0123456789",
    PYCARET_ARTIFACT_DIR=str(tmp / "artifacts"),
    PYCARET_SMTP_HOST="smtp.test",
    PYCARET_ACADEMY_CORS_ORIGINS=f'["{origin}"]',
    PYCARET_RATE_LIMIT_ACADEMY_AUTH_IP="100",
    PYCARET_RATE_LIMIT_ACADEMY_VERIFY_IP="100",
)

import uvicorn  # noqa: E402
from sqlalchemy import update  # noqa: E402

from pycaret_server import mailer  # noqa: E402
from pycaret_server.academy.catalog import get_course  # noqa: E402
from pycaret_server.app import create_app  # noqa: E402
from pycaret_server.db import AcademyExamAttempt, Base  # noqa: E402
from pycaret_server.db import session as sess  # noqa: E402

outbox: list = []
mailer.deliver = outbox.append
Base.metadata.create_all(sess.engine)
app = create_app()


@app.get("/__e2e__/mails")
def mails() -> list[dict]:
    return [
        {
            "to": m["To"],
            "subject": m["Subject"],
            "text": m.get_body(preferencelist=("plain",)).get_content(),
            "html": m.get_body(preferencelist=("html",)).get_content(),
            "attachments": [a.get_filename() for a in m.iter_attachments()],
        }
        for m in outbox
    ]


@app.get("/__e2e__/right/{attempt_id}")
def right(attempt_id: str) -> dict:
    """``{prompt: [texts of the right options]}`` in both languages."""
    with sess.session_factory() as db:
        attempt = db.get(AcademyExamAttempt, attempt_id)
        course = get_course(attempt.course_id)
        return {
            course.question(i["qid"]).prompt[attempt.locale]: [
                o.text[attempt.locale] for o in course.question(i["qid"]).options if o.correct
            ]
            for i in attempt.plan
        }


@app.post("/__e2e__/expire/{attempt_id}")
def expire(attempt_id: str) -> dict:
    with sess.session_factory() as db:
        db.execute(
            update(AcademyExamAttempt)
            .where(AcademyExamAttempt.id == attempt_id)
            .values(expires_at=datetime.now(UTC) - timedelta(hours=1))
        )
        db.commit()
    return {"ok": True}


uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
