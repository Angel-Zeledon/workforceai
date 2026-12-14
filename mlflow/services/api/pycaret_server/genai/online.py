"""Online evaluation: judges that score a sample of live traces in the background.

A rule picks traces (an app, a source), takes a deterministic share of them
(``sample_rate``: a hash of rule id and trace id, so a trace is in or out for good and a
retry never double-scores) once they have settled (no new spans for
``genai_online_settle_seconds``), and grades each one:

* ``kind="llm"``: an LLM endpoint grades the answer against the rule's rubric, through
  :func:`pycaret_server.llm_endpoints.internal.chat_once` (the endpoint's budget, rate
  limit, caps and usage rows apply) and the same strict-JSON judge as judge runs.
* ``kind="heuristic"``: a rule-based check (answer present, no error, latency, cost, text
  contained or matching a pattern). No model call, no cost.

Caps: ``genai_online_max_per_tick`` traces per rule per run of the job, the rule's own daily
budget (USD, reset at 00:00 UTC), and the evaluation account's ``max_online_evals_per_day``
for model-judged verdicts. A cap reached pauses the rule until the next day and is shown as
``last_error`` (``genai_online_budget_reached`` / ``genai_online_cap_reached``); the traces
that arrive meanwhile are not scored (a sample, not a queue). Verdicts are advisory
feedback rows (``source="judge"``, ``online_rule_id`` set): they never change the trace
beyond its mean ``judge_score``. When the mean of a rule's latest verdicts falls under
``alert_below`` an alert opens and the ``genai.alert`` webhook fires; it resolves by itself
when the mean recovers, or by hand.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select, update

from pycaret_server.config import get_settings
from pycaret_server.errors import ApiError
from pycaret_server.genai import judge_jobs, service
from pycaret_server.genai.models import (
    GenaiFeedback,
    GenaiOnlineAlert,
    GenaiOnlineRule,
    GenaiTrace,
)
from pycaret_server.llm_eval import judge as judge_mod

_log = logging.getLogger(__name__)

#: Rule-based checks: name -> whether it needs a parameter (``number`` or ``text``).
HEURISTICS: dict[str, str | None] = {
    "answer_present": None,
    "no_error": None,
    "latency_under_ms": "number",
    "cost_under_usd": "number",
    "contains": "text",
    "not_contains": "text",
    "matches": "text",
}
KINDS = ("llm", "heuristic")
#: Verdicts one alert check averages at most.
ALERT_WINDOW = timedelta(hours=24)
#: Failed model calls after which a rule stops for this run of the job.
MAX_FAILURES_PER_TICK = 3
#: Verdict rows a series reads at most.
SERIES_MAX_ROWS = 20_000

_APP: Any = None


def set_app(app: Any) -> None:
    """The FastAPI app the model calls need (rate limiter lives on it); set at startup."""
    global _APP
    _APP = app


def _session() -> Any:
    from pycaret_server.llm_endpoints.core import session_factory

    return session_factory()()


# ------------------------------------------------------------ sampling


def sampled(rule_id: str, trace_id: str, rate: float) -> bool:
    """Whether ``trace_id`` is in this rule's sample: stable for a given rule and trace."""
    if rate >= 1:
        return True
    if rate <= 0:
        return False
    digest = hashlib.sha256(f"{rule_id}:{trace_id}".encode()).digest()
    return int.from_bytes(digest[:8], "big") / 2**64 < rate


# ------------------------------------------------------------ heuristics


@dataclass
class TraceFacts:
    status: str
    duration_ms: float | None
    cost_usd: float
    output: str | None


def check_heuristic(name: str, param: str | None, facts: TraceFacts) -> tuple[float, str]:
    """Score 1.0 (passes) or 0.0 (fails) with a short reason."""
    out = facts.output or ""
    p = param or ""
    if name == "answer_present":
        ok = bool(out.strip())
        return (1.0, "the trace has an answer") if ok else (0.0, "the trace has no answer")
    if name == "no_error":
        ok = facts.status != "error"
        return (1.0, "no step failed") if ok else (0.0, "a step of the trace failed")
    if name == "latency_under_ms":
        limit = float(p)
        ms = facts.duration_ms or 0.0
        return (1.0 if ms <= limit else 0.0), f"{round(ms)} ms (limit {round(limit)} ms)"
    if name == "cost_under_usd":
        limit = float(p)
        return (1.0 if facts.cost_usd <= limit else 0.0), (
            f"{facts.cost_usd:.6f} USD (limit {limit:g} USD)"
        )
    if name == "contains":
        ok = p.lower() in out.lower()
        return (1.0, "the answer has the text") if ok else (0.0, "the answer lacks the text")
    if name == "not_contains":
        ok = p.lower() not in out.lower()
        return (1.0, "the answer avoids the text") if ok else (0.0, "the answer has the text")
    if name == "matches":
        from pycaret_server.genai.masking import compile_pattern

        ok = compile_pattern(p).search(out) is not None
        return (1.0, "the answer matches the pattern") if ok else (0.0, "no match in the answer")
    return 0.0, "unknown check"


def validate_heuristic(name: str | None, param: str | None) -> str | None:
    """``None`` when the check and its parameter are valid, else a short reason code."""
    if name not in HEURISTICS:
        return "heuristic"
    need = HEURISTICS[name]
    p = (param or "").strip()
    if need is None:
        return None
    if not p:
        return "param_required"
    if need == "number":
        try:
            if float(p) < 0 or float(p) != float(p):
                return "param_number"
        except ValueError:
            return "param_number"
    elif len(p) > 300:
        return "param_too_long"
    elif name == "matches":
        from pycaret_server.genai.masking import compile_pattern

        try:
            compile_pattern(p)
        except ApiError as e:
            return str(e.params.get("reason") or "pattern_syntax")
    return None


# ------------------------------------------------------------ helpers


def _today(now: datetime) -> str:
    return now.strftime("%Y-%m-%d")


def evals_today(db: Any, workspace_id: str) -> int:
    """Model-judged verdicts the workspace's online rules wrote since 00:00 UTC."""
    return int(
        db.scalar(
            select(func.count())
            .select_from(GenaiFeedback)
            .join(GenaiOnlineRule, GenaiOnlineRule.id == GenaiFeedback.online_rule_id)
            .where(
                GenaiFeedback.workspace_id == workspace_id,
                GenaiOnlineRule.kind == "llm",
                GenaiFeedback.created_at >= service.day_start(),
            )
        )
        or 0
    )


def daily_eval_cap(db: Any, workspace_id: str) -> int | None:
    lim = service._plan_limits(db, workspace_id)  # noqa: SLF001
    return getattr(lim, "max_online_evals_per_day", None) if lim is not None else None


def max_rules(db: Any, workspace_id: str) -> int:
    cap = get_settings().genai_max_online_rules
    lim = service._plan_limits(db, workspace_id)  # noqa: SLF001
    plan_cap = getattr(lim, "max_online_rules", None) if lim is not None else None
    return min(cap, plan_cap) if plan_cap is not None else cap


def _set_error(rule_id: str, code: str | None) -> None:
    with _session() as db:
        db.execute(
            update(GenaiOnlineRule).where(GenaiOnlineRule.id == rule_id).values(last_error=code)
        )
        db.commit()


def _record_verdict(
    rule_id: str, trace_pk: str, ws: str, name: str, score: float, reason: str | None
) -> None:
    with _session() as db:
        trace = db.get(GenaiTrace, trace_pk)
        if trace is None:
            return
        db.add(
            GenaiFeedback(
                trace_pk=trace_pk,
                workspace_id=ws,
                source="judge",
                score=score,
                reason=(reason or "")[:400] or None,
                judge_name=name[:60],
                online_rule_id=rule_id,
                created_at=datetime.now(UTC),
            )
        )
        db.flush()
        judge_jobs.refresh_judge_score(db, trace)
        db.commit()


def _spend(rule_id: str, micro: int) -> None:
    with _session() as db:
        db.execute(
            update(GenaiOnlineRule)
            .where(GenaiOnlineRule.id == rule_id)
            .values(spent_micro=GenaiOnlineRule.spent_micro + micro)
        )
        db.commit()


# ------------------------------------------------------------ the job


def run_tick(app: Any = None) -> int:
    """One run of the job: every enabled rule scores its newly settled, sampled traces."""
    s = get_settings()
    if not (s.genai_enabled and s.genai_online_enabled):
        return 0
    with _session() as db:
        ids = list(
            db.scalars(select(GenaiOnlineRule.id).where(GenaiOnlineRule.enabled.is_(True)))
        )
    total = 0
    for rid in ids:
        try:
            total += process_rule(app or _APP, rid)
        except Exception:  # noqa: BLE001 - one rule never stops the others
            _log.exception("online rule %s failed", rid)
            try:
                _set_error(rid, "genai_online_judge_failed")
            except Exception:  # noqa: BLE001
                _log.exception("online rule %s: could not store the error", rid)
    return total


def _claim(rule_id: str, now: datetime) -> dict[str, Any] | None:
    """Pick the rule's traces for this run and advance its cursor (atomically, so two
    processes never score the same trace). ``None`` = nothing to do."""
    s = get_settings()
    boundary = now - timedelta(seconds=s.genai_online_settle_seconds)
    with _session() as db:
        rule = db.get(GenaiOnlineRule, rule_id)
        if rule is None or not rule.enabled:
            return None
        day = _today(now)
        if rule.spent_day != day:
            rule.spent_day, rule.spent_micro = day, 0
        spent, budget = rule.spent_micro, rule.daily_budget_micro
        cursor = rule.cursor_at or rule.created_at
        cfg = {
            "id": rule.id,
            "ws": rule.workspace_id,
            "name": rule.name,
            "kind": rule.kind,
            "heuristic": rule.heuristic,
            "param": rule.heuristic_param,
            "endpoint": rule.endpoint,
            "rubric": rule.rubric,
            "created_by": rule.created_by,
            "rate": rule.sample_rate,
        }
        paused: str | None = None
        if rule.kind == "llm":
            cap = daily_eval_cap(db, rule.workspace_id)
            if budget and spent >= budget:
                paused = "genai_online_budget_reached"
            elif cap is not None and evals_today(db, rule.workspace_id) >= cap:
                paused = "genai_online_cap_reached"
        stmt = select(GenaiTrace).where(
            GenaiTrace.workspace_id == rule.workspace_id,
            GenaiTrace.created_at > cursor,
            GenaiTrace.created_at <= boundary,
        )
        if rule.service:
            stmt = stmt.where(GenaiTrace.service == rule.service)
        if rule.source:
            stmt = stmt.where(GenaiTrace.source == rule.source)
        rows = list(
            db.scalars(
                stmt.order_by(GenaiTrace.created_at, GenaiTrace.id).limit(
                    min(2000, s.genai_online_max_per_tick * 50)
                )
            )
        )
        picked: list[str] = []
        new_cursor = cursor
        if paused:
            # A paused rule skips what arrives meanwhile: it is a sample, not a queue.
            new_cursor = rows[-1].created_at if rows else cursor
            rows = []
        for t in rows:
            new_cursor = t.created_at
            if sampled(rule.id, t.trace_id, rule.sample_rate):
                picked.append(t.id)
                if len(picked) >= s.genai_online_max_per_tick:
                    break
        res = db.execute(
            update(GenaiOnlineRule)
            .where(
                GenaiOnlineRule.id == rule_id,
                GenaiOnlineRule.cursor_at == cursor
                if rule.cursor_at is not None
                else GenaiOnlineRule.cursor_at.is_(None),
            )
            .values(
                cursor_at=new_cursor,
                last_run_at=now,
                spent_day=rule.spent_day,
                spent_micro=rule.spent_micro,
                last_error=paused if paused else rule.last_error,
            )
        )
        db.commit()
        if res.rowcount == 0:
            return None  # another process took this run
    cfg["picked"] = picked
    cfg["paused"] = paused
    return cfg


def process_rule(app: Any, rule_id: str) -> int:
    """Score the rule's newly settled sampled traces. Returns the verdicts written."""
    now = datetime.now(UTC)
    cfg = _claim(rule_id, now)
    if cfg is None:
        return 0
    done = failed = 0
    stopped: str | None = cfg["paused"]
    for pk in cfg["picked"]:
        try:
            outcome = _score_one(app, cfg, pk)
        except _Stop as stop:
            stopped = stop.code
            break
        if outcome is None:
            continue
        if outcome:
            done += 1
        else:
            failed += 1
            if failed >= MAX_FAILURES_PER_TICK:
                stopped = "genai_online_judge_failed"
                break
    if stopped:
        _set_error(rule_id, stopped)
    elif cfg["picked"] and (done or not failed):
        _set_error(rule_id, None)
    try:
        check_alert(rule_id)
    except Exception:  # noqa: BLE001 - alerting never stops scoring
        _log.exception("online rule %s: alert check failed", rule_id)
    return done


class _Stop(Exception):  # noqa: N818 - control flow inside this module only
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _score_one(app: Any, cfg: dict[str, Any], trace_pk: str) -> bool | None:
    """``True`` = verdict written, ``False`` = the judge failed, ``None`` = skipped."""
    with _session() as db:
        trace = db.get(GenaiTrace, trace_pk)
        if trace is None or trace.workspace_id != cfg["ws"]:
            return None
        inp, out = judge_jobs.trace_io(db, trace)
        expected = judge_jobs.corrected_answer(db, trace.id)
        facts = TraceFacts(
            status=trace.status,
            duration_ms=float(trace.duration_ms) if trace.duration_ms is not None else None,
            cost_usd=(trace.cost_micro or 0) / 1_000_000,
            output=out,
        )
    if cfg["kind"] == "heuristic":
        try:
            score, reason = check_heuristic(cfg["heuristic"] or "", cfg["param"], facts)
        except (ValueError, ApiError):
            return False
        _record_verdict(cfg["id"], trace_pk, cfg["ws"], cfg["name"], score, reason)
        return True
    if not out:
        return None  # nothing to grade yet; the trace is not retried
    return _llm_verdict(app, cfg, trace_pk, inp, out, expected)


def _llm_verdict(
    app: Any, cfg: dict[str, Any], trace_pk: str, inp: str | None, out: str, expected: str | None
) -> bool:
    from pycaret_server.llm_endpoints import internal

    with _session() as db:
        rule = db.get(GenaiOnlineRule, cfg["id"])
        if rule is None or not rule.enabled:
            raise _Stop("genai_online_rule_stopped")
        if rule.daily_budget_micro and rule.spent_micro >= rule.daily_budget_micro:
            raise _Stop("genai_online_budget_reached")
        cap = daily_eval_cap(db, cfg["ws"])
        if cap is not None and evals_today(db, cfg["ws"]) >= cap:
            raise _Stop("genai_online_cap_reached")
        user_id = cfg["created_by"] or _fallback_user(db, cfg["ws"])
    if user_id is None or app is None:
        raise _Stop("genai_online_judge_failed")
    msgs = judge_mod.build_messages(cfg["rubric"], inp or "", expected, out)
    try:
        outcome = asyncio.run(
            internal.chat_once(
                app, user_id, cfg["ws"], cfg["endpoint"], msgs, max_tokens=judge_mod.MAX_JUDGE_TOKENS
            )
        )
    except ApiError as e:
        if e.code == "llm_budget_exceeded":
            raise _Stop("genai_online_budget_reached") from e
        _log.warning("online rule %s: judge call failed (%s)", cfg["id"], e.code)
        return False
    _spend(cfg["id"], int(outcome.cost_micro or 0))
    verdict = judge_mod.parse_verdict(outcome.content)
    if verdict is None:
        return False
    _record_verdict(cfg["id"], trace_pk, cfg["ws"], cfg["name"], verdict[0], verdict[1])
    return True


def _fallback_user(db: Any, workspace_id: str) -> str | None:
    from pycaret_server.db import WorkspaceMember

    return db.scalar(
        select(WorkspaceMember.user_id)
        .where(WorkspaceMember.workspace_id == workspace_id)
        .order_by(WorkspaceMember.created_at)
        .limit(1)
    )


# ------------------------------------------------------------ alerts


def latest_scores(db: Any, rule_id: str, n: int, since: datetime) -> list[float]:
    return [
        float(x)
        for x in db.scalars(
            select(GenaiFeedback.score)
            .where(
                GenaiFeedback.online_rule_id == rule_id,
                GenaiFeedback.score.is_not(None),
                GenaiFeedback.created_at >= since,
            )
            .order_by(GenaiFeedback.created_at.desc())
            .limit(n)
        )
    ]


def check_alert(rule_id: str) -> GenaiOnlineAlert | None:
    """Open an alert when the mean of the latest verdicts (24 h) is under ``alert_below``;
    resolve the open one when it is back above. Returns the alert that was opened."""
    now = datetime.now(UTC)
    opened: GenaiOnlineAlert | None = None
    with _session() as db:
        rule = db.get(GenaiOnlineRule, rule_id)
        if rule is None:
            return None
        current = db.scalar(
            select(GenaiOnlineAlert).where(
                GenaiOnlineAlert.rule_id == rule_id, GenaiOnlineAlert.status == "open"
            )
        )
        if rule.alert_below is None:
            return None
        scores = latest_scores(db, rule_id, rule.alert_min_samples, now - ALERT_WINDOW)
        if len(scores) < rule.alert_min_samples:
            return None
        mean = sum(scores) / len(scores)
        if mean < rule.alert_below and current is None:
            opened = GenaiOnlineAlert(
                workspace_id=rule.workspace_id,
                rule_id=rule.id,
                rule_name=rule.name,
                status="open",
                mean_score=round(mean, 4),
                threshold=rule.alert_below,
                samples=len(scores),
                opened_at=now,
            )
            db.add(opened)
            db.commit()
            db.refresh(opened)
        elif mean >= rule.alert_below and current is not None:
            current.status, current.resolved_at = "resolved", now
            db.commit()
    if opened is not None:
        _notify(opened)
    return opened


def _notify(alert: GenaiOnlineAlert) -> None:
    try:
        from pycaret_server.webhooks import fire_event_async

        fire_event_async(
            "genai.alert",
            {
                "workspace_id": alert.workspace_id,
                "alert_id": alert.id,
                "rule_id": alert.rule_id,
                "rule": alert.rule_name,
                "mean_score": alert.mean_score,
                "threshold": alert.threshold,
                "samples": alert.samples,
            },
        )
    except Exception:  # noqa: BLE001 - a webhook outage never breaks scoring
        _log.exception("genai alert webhook failed")


# ------------------------------------------------------------ reading


def stats_24h(db: Any, rule: GenaiOnlineRule) -> dict[str, Any]:
    since = datetime.now(UTC) - ALERT_WINDOW
    scores = [
        float(x)
        for x in db.scalars(
            select(GenaiFeedback.score).where(
                GenaiFeedback.online_rule_id == rule.id,
                GenaiFeedback.score.is_not(None),
                GenaiFeedback.created_at >= since,
            )
        )
    ]
    if not scores:
        return {"samples": 0, "mean_score": None, "pass_rate": None}
    return {
        "samples": len(scores),
        "mean_score": round(sum(scores) / len(scores), 4),
        "pass_rate": round(sum(1 for x in scores if x >= rule.pass_score) / len(scores), 4),
    }


def series(db: Any, rule: GenaiOnlineRule, bucket: str, days: int) -> list[dict[str, Any]]:
    """Verdicts of a rule per hour or day (UTC), oldest first, empty buckets left out."""
    since = datetime.now(UTC) - timedelta(days=days)
    rows = db.execute(
        select(GenaiFeedback.created_at, GenaiFeedback.score)
        .where(
            GenaiFeedback.online_rule_id == rule.id,
            GenaiFeedback.score.is_not(None),
            GenaiFeedback.created_at >= since,
        )
        .order_by(GenaiFeedback.created_at)
        .limit(SERIES_MAX_ROWS)
    ).all()
    buckets: dict[str, list[float]] = {}
    for ts, score in rows:
        t = ts if ts.tzinfo else ts.replace(tzinfo=UTC)
        key = (
            t.strftime("%Y-%m-%dT%H:00:00Z") if bucket == "hour" else t.strftime("%Y-%m-%dT00:00:00Z")
        )
        buckets.setdefault(key, []).append(float(score))
    return [
        {
            "t": k,
            "samples": len(v),
            "mean_score": round(sum(v) / len(v), 4),
            "pass_rate": round(sum(1 for x in v if x >= rule.pass_score) / len(v), 4),
        }
        for k, v in sorted(buckets.items())
    ]


_NAME_OK = re.compile(r"^[^\x00-\x1f]{1,60}$")


def name_ok(name: str) -> bool:
    return bool(_NAME_OK.match(name.strip()))
