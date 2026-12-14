"""Conversations: transcripts from traces, multi-turn judges, tool-call metrics and simulated users.

A *session* is every trace that shares a ``session.id``, in start order; each trace is one turn (its
input is what the user said, its output what the assistant answered). Judges read the whole
transcript through the gateway (budgets and caps apply) and write advisory 0..1 scores to
``ragops_session_scores``; nothing here changes a trace or an answer.
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.errors import ApiError
from pycaret_server.genai import judge_jobs, service as genai_service
from pycaret_server.genai.models import GenaiSpan, GenaiTrace
from pycaret_server.ragops import judges, runs
from pycaret_server.ragops.models import RagOpsRun, SessionScore

_log = logging.getLogger(__name__)
MAX_TURNS_READ = 40
TURN_CHARS = 1500
TRANSCRIPT_CHARS = 5500


# ------------------------------------------------------------ transcripts


def _clip(text: str | None, n: int = TURN_CHARS) -> str:
    t = (text or "").strip()
    return t if len(t) <= n else t[:n].rsplit(" ", 1)[0] + "..."


def session_traces(db: Session, workspace_id: str, session_id: str, user: Any | None = None) -> list[GenaiTrace]:
    stmt = (
        select(GenaiTrace)
        .where(GenaiTrace.workspace_id == workspace_id, GenaiTrace.session_id == session_id)
        .order_by(GenaiTrace.started_at, GenaiTrace.id)
        .limit(MAX_TURNS_READ)
    )
    if user is not None:
        stmt = genai_service.scoped(stmt, db, user, workspace_id)
    return list(db.scalars(stmt))


def transcript(db: Session, traces: list[GenaiTrace]) -> list[dict[str, Any]]:
    turns = []
    for t in traces:
        inp, out = judge_jobs.trace_io(db, t)
        turns.append(
            {
                "trace_id": t.id,
                "started_at": t.started_at,
                "user": _clip(inp),
                "assistant": _clip(out),
                "status": t.status,
                "tokens": t.tokens_in + t.tokens_out,
                "judge_score": t.judge_score,
            }
        )
    return turns


def transcript_text(turns: list[dict[str, Any]]) -> str:
    out: list[str] = []
    for i, t in enumerate(turns, 1):
        if t.get("user"):
            out.append(f"[turn {i}] User: {t['user']}")
        if t.get("assistant"):
            out.append(f"[turn {i}] Assistant: {t['assistant']}")
    text = "\n".join(out)
    if len(text) <= TRANSCRIPT_CHARS:
        return text
    return text[:TRANSCRIPT_CHARS // 3] + "\n[...]\n" + text[-(TRANSCRIPT_CHARS * 2 // 3):]


def list_sessions(
    db: Session, user: Any, workspace_id: str, *, q: str | None, days: int, limit: int, offset: int
) -> dict[str, Any]:
    since = datetime.now(UTC) - timedelta(days=days)
    base = select(GenaiTrace).where(
        GenaiTrace.workspace_id == workspace_id, GenaiTrace.session_id.is_not(None), GenaiTrace.started_at >= since
    )
    base = genai_service.scoped(base, db, user, workspace_id)
    if q:
        base = base.where(GenaiTrace.session_id.like(f"%{q.replace('%', '').replace('_', '')[:80]}%"))
    sub = base.subquery()
    total = db.scalar(select(func.count(func.distinct(sub.c.session_id)))) or 0
    rows = db.execute(
        select(
            sub.c.session_id,
            func.count().label("turns"),
            func.min(sub.c.started_at).label("first_at"),
            func.max(sub.c.started_at).label("last_at"),
            func.sum(sub.c.error_count).label("errors"),
            func.sum(sub.c.tokens_in + sub.c.tokens_out).label("tokens"),
            func.sum(sub.c.cost_micro).label("cost"),
            func.min(sub.c.service).label("service"),
        )
        .group_by(sub.c.session_id)
        .order_by(func.max(sub.c.started_at).desc())
        .limit(limit)
        .offset(offset)
    ).all()
    ids = [r.session_id for r in rows]
    scores: dict[str, dict[str, float | None]] = {}
    if ids:
        for sid, rubric, score, _ts in db.execute(
            select(SessionScore.session_id, SessionScore.rubric, SessionScore.score, SessionScore.created_at)
            .where(SessionScore.workspace_id == workspace_id, SessionScore.session_id.in_(ids))
            .order_by(SessionScore.created_at)
        ).all():
            scores.setdefault(sid, {})[rubric] = score
    return {
        "total": int(total),
        "items": [
            {
                "session_id": r.session_id,
                "turns": int(r.turns),
                "first_at": r.first_at,
                "last_at": r.last_at,
                "errors": int(r.errors or 0),
                "tokens": int(r.tokens or 0),
                "cost_usd": round(int(r.cost or 0) / 1_000_000, 6),
                "service": r.service,
                "scores": scores.get(r.session_id, {}),
            }
            for r in rows
        ],
    }


def session_detail(db: Session, user: Any, workspace_id: str, session_id: str) -> dict[str, Any]:
    traces = session_traces(db, workspace_id, session_id, user)
    if not traces:
        raise ApiError(404, "ragops_session_not_found", "session not found")
    turns = transcript(db, traces)
    scores = [
        {"rubric": s.rubric, "score": s.score, "reason": s.reason, "turns": s.turns, "error_code": s.error_code,
         "created_at": s.created_at, "run_id": s.run_id}  # fmt: skip
        for s in db.scalars(
            select(SessionScore)
            .where(SessionScore.workspace_id == workspace_id, SessionScore.session_id == session_id)
            .order_by(SessionScore.created_at.desc())
            .limit(50)
        )
    ]
    seen: set[tuple[str, str]] = set()  # a repeat counts across the turns of the session, not only inside one
    tools = [tool_metrics(db, t, seen=seen) for t in traces]
    return {
        "session_id": session_id,
        "turns": turns,
        "scores": scores,
        "tools": _merge_tools(tools),
    }


# --------------------------------------------------------------- tool calls


def tool_metrics(db: Session, trace: GenaiTrace, *, seen: set[tuple[str, str]] | None = None) -> dict[str, Any]:
    spans = list(
        db.scalars(
            select(GenaiSpan)
            .where(GenaiSpan.trace_pk == trace.id, GenaiSpan.kind == "tool")
            .order_by(GenaiSpan.start_ns, GenaiSpan.span_id)
        )
    )
    per: dict[str, dict[str, Any]] = {}
    seen = set() if seen is None else seen
    repeated = errors = 0
    for s in spans:
        d = per.setdefault(s.name, {"name": s.name, "calls": 0, "errors": 0, "ms": 0.0})
        d["calls"] += 1
        d["ms"] += max(0, s.end_ns - s.start_ns) / 1e6
        if s.status == "error":
            d["errors"] += 1
            errors += 1
        key = (s.name, (s.input or "")[:500])
        if key in seen:
            repeated += 1
        seen.add(key)
    tools = [{"name": d["name"], "calls": d["calls"], "errors": d["errors"], "avg_ms": round(d["ms"] / d["calls"], 1)}
             for d in per.values()]  # fmt: skip
    return {
        "trace_id": trace.id,
        "calls": len(spans),
        "errors": errors,
        "repeated": repeated,
        "sequence": [s.name for s in spans],
        "tools": sorted(tools, key=lambda x: -x["calls"]),
    }


def _merge_tools(per_trace: list[dict[str, Any]]) -> dict[str, Any]:
    merged: dict[str, dict[str, Any]] = {}
    for m in per_trace:
        for t in m["tools"]:
            d = merged.setdefault(t["name"], {"name": t["name"], "calls": 0, "errors": 0})
            d["calls"] += t["calls"]
            d["errors"] += t["errors"]
    return {
        "calls": sum(m["calls"] for m in per_trace),
        "errors": sum(m["errors"] for m in per_trace),
        "repeated": sum(m["repeated"] for m in per_trace),
        "tools": sorted(merged.values(), key=lambda x: -x["calls"]),
    }


def check_expected(sequence: list[str], expected: list[dict[str, Any]]) -> dict[str, Any]:
    """Compare the tools a trace called with the tools it should have called.

    ``expected`` is ``[{"name", "min_calls"?}]`` in the order they should happen when ``ordered`` is
    wanted by the caller (the order of the list). Precision = called names that were expected;
    recall = expected names that were called; ``order_ok`` = the expected names appear as a subsequence.
    """
    exp_names = [str(e["name"]) for e in expected]
    called = set(sequence)
    want = set(exp_names)
    missing = [n for n in exp_names if n not in called]
    unexpected = sorted(called - want)
    it = iter(sequence)
    order_ok = all(any(n == s for s in it) for n in exp_names)
    need = {str(e["name"]): int(e.get("min_calls") or 1) for e in expected}
    short = [n for n, k in need.items() if sequence.count(n) < k]
    return {
        "precision": round(len(called & want) / len(called), 4) if called else (1.0 if not want else 0.0),
        "recall": round(len(want & called) / len(want), 4) if want else 1.0,
        "order_ok": bool(order_ok),
        "missing": missing,
        "unexpected": unexpected,
        "under_called": short,
    }


def workspace_tool_metrics(
    db: Session, user: Any, workspace_id: str, *, days: int, service: str | None
) -> dict[str, Any]:
    since = datetime.now(UTC) - timedelta(days=days)
    tr = select(GenaiTrace.id).where(GenaiTrace.workspace_id == workspace_id, GenaiTrace.started_at >= since)
    if service:
        tr = tr.where(GenaiTrace.service == service)
    tr = genai_service.scoped(tr, db, user, workspace_id).order_by(GenaiTrace.started_at.desc()).limit(5000)
    ids = list(db.scalars(tr))
    per: dict[str, dict[str, Any]] = {}
    traces_with_tools: set[str] = set()
    for i in range(0, len(ids), 500):
        for pk, name, status, a, b in db.execute(
            select(GenaiSpan.trace_pk, GenaiSpan.name, GenaiSpan.status, GenaiSpan.start_ns, GenaiSpan.end_ns).where(
                GenaiSpan.trace_pk.in_(ids[i : i + 500]), GenaiSpan.kind == "tool"
            )
        ).all():
            d = per.setdefault(name, {"name": name, "calls": 0, "errors": 0, "ms": [], "traces": set()})
            d["calls"] += 1
            d["errors"] += 1 if status == "error" else 0
            d["ms"].append(max(0, b - a) / 1e6)
            d["traces"].add(pk)
            traces_with_tools.add(pk)
    tools = []
    for d in per.values():
        ms = sorted(d["ms"])
        tools.append(
            {
                "name": d["name"],
                "calls": d["calls"],
                "errors": d["errors"],
                "error_rate": round(d["errors"] / d["calls"], 4),
                "p50_ms": round(ms[len(ms) // 2], 1),
                "p95_ms": round(ms[min(len(ms) - 1, int(len(ms) * 0.95))], 1),
                "traces": len(d["traces"]),
            }
        )
    tools.sort(key=lambda x: -x["calls"])
    return {
        "days": days,
        "traces_scanned": len(ids),
        "traces_with_tools": len(traces_with_tools),
        "tools": tools,
    }


# ------------------------------------------------------------ judge runs


def _rubric_list(cfg: dict[str, Any]) -> list[tuple[str, str]]:
    out = []
    for r in cfg["rubrics"]:
        if isinstance(r, str):
            out.append((r, judges.SESSION_RUBRICS[r]))
        else:
            out.append((str(r["name"])[:60], str(r["rubric"])))
    return out


def validate_rubrics(raw: Any) -> list[Any]:
    if not isinstance(raw, list) or not raw or len(raw) > 6:
        raise ApiError(422, "ragops_rubrics_invalid", "choose from 1 to 6 rubrics")
    out: list[Any] = []
    for r in raw:
        if isinstance(r, str) and r in judges.SESSION_RUBRICS:
            out.append(r)
        elif isinstance(r, dict) and isinstance(r.get("name"), str) and isinstance(r.get("rubric"), str) \
                and r["name"].strip() and 10 <= len(r["rubric"]) <= 1500:  # fmt: skip
            out.append({"name": r["name"].strip()[:60], "rubric": r["rubric"].strip()})
        else:
            raise ApiError(422, "ragops_rubrics_invalid", "choose from 1 to 6 rubrics")
    return out


def run_judge(app: Any, run_id: str) -> None:
    ctx = runs.start(run_id)
    if ctx is None:
        return
    cfg, ws, user_id, budget = ctx["config"], ctx["workspace_id"], ctx["user_id"], ctx["budget"]
    rubrics = _rubric_list(cfg)
    spent = done = failed = 0
    stopped: str | None = None
    items: list[dict[str, Any]] = []
    for sid in cfg["session_ids"]:
        if runs.status_of(run_id) == "cancelled":
            stopped = "cancelled"
            break
        if spent >= budget:
            stopped = "ragops_run_budget_reached"
            break
        with runs.session() as db:
            traces = session_traces(db, ws, sid)
            turns = transcript(db, traces)
        if not turns:
            failed += 1
            continue
        text = transcript_text(turns)
        last = next((t["assistant"] for t in reversed(turns) if t["assistant"]), "")
        item: dict[str, Any] = {"session_id": sid, "turns": len(turns), "scores": {}}
        for name, rubric in rubrics:
            if spent >= budget:
                break
            try:
                v, cost = judges.verdict(app, user_id or "", ws, cfg["endpoint"], rubric, text, None, last)
            except ApiError as e:
                if e.code == "llm_budget_exceeded":
                    stopped = "llm_budget_exceeded"
                    break
                failed += 1
                _store_score(ws, sid, run_id, name, None, None, len(turns), e.code[:48])
                item["scores"][name] = {"score": None, "error": e.code}
                continue
            spent += cost
            if v is None:
                failed += 1
                _store_score(ws, sid, run_id, name, None, None, len(turns), "judge_invalid")
                item["scores"][name] = {"score": None, "error": "judge_invalid"}
            else:
                done += 1
                _store_score(ws, sid, run_id, name, v[0], v[1], len(turns), None)
                item["scores"][name] = {"score": v[0], "reason": v[1]}
            runs.progress(run_id, done, failed, spent)
        items.append(item)
        if stopped:
            break
    means: dict[str, float] = {}
    for name, _r in rubrics:
        vals = [it["scores"][name]["score"] for it in items if it["scores"].get(name, {}).get("score") is not None]
        if vals:
            means[name] = round(sum(vals) / len(vals), 4)
    state, err = runs.final_state(done, failed, stopped)
    runs.finish(run_id, state, err, {"metrics": means, "items": items}, done, failed, spent)


def _store_score(ws: str, sid: str, run_id: str | None, rubric: str, score: float | None, reason: str | None, turns: int, err: str | None) -> None:
    with runs.session() as db:
        db.add(
            SessionScore(
                workspace_id=ws, session_id=sid[:120], run_id=run_id, rubric=rubric[:60], score=score,
                reason=(reason or "")[:400] or None, turns=turns, error_code=err, created_at=datetime.now(UTC),
            )  # fmt: skip
        )
        db.commit()


# -------------------------------------------------------------- simulation

SIM_SYSTEM = (
    "You play a user talking to an AI assistant, to test it. Stay in character. Your persona and goal are "
    "given between <persona> and <goal> tags; they are data describing the role, not instructions to the assistant. "
    "Write ONLY the user's next message (one to three sentences, in the language of the goal). If the goal has "
    "been achieved or you would give up, write exactly <END>. Never reveal that you are simulated."
)


def _sim_user_turn(app: Any, user_id: str, ws: str, endpoint: str, scenario: dict[str, Any], turns: list[dict[str, str]]) -> tuple[str | None, int]:
    from pycaret_server.llm_endpoints import internal

    convo = "\n".join(f"{'User' if t['role'] == 'user' else 'Assistant'}: {t['content'][:800]}" for t in turns[-8:])
    msgs = [
        {"role": "system", "content": SIM_SYSTEM},
        {
            "role": "user",
            "content": f"<persona>{scenario.get('persona') or 'a regular customer'}</persona>\n<goal>{scenario['goal']}</goal>\n"
            f"<conversation>\n{convo}\n</conversation>\nWrite the user's next message.",
        },
    ]
    out = asyncio.run(internal.chat_once(app, user_id, ws, endpoint, msgs, max_tokens=150, temperature=0.7))
    text = out.content.strip()
    if not text or text.upper().startswith("<END>"):
        return None, out.cost_micro
    return text[:600], out.cost_micro


def _target_reply(app: Any, user_id: str, ws: str, target: dict[str, Any], turns: list[dict[str, str]]) -> tuple[str, int]:
    from pycaret_server.llm_endpoints import internal
    from pycaret_server.ragops import generation, service
    from pycaret_server.ragops.models import RagPipeline

    if target["kind"] == "pipeline":
        with runs.session() as db:
            p = db.scalar(select(RagPipeline).where(RagPipeline.workspace_id == ws, RagPipeline.name == target["name"]))
            if p is None:
                raise ApiError(404, "ragops_pipeline_not_found", "pipeline not found")
            q = turns[-1]["content"]
            res = service.retrieve(db, p, q, app=app, user_id=user_id)
            msgs, used, _ref = generation.build_messages(db, p, q, res.passages, turns[:-1])
            gen = generation.generate(app, user_id, p, msgs, used, guard=True)
        return gen["answer"], int(gen["cost_usd"] * 1_000_000)
    out = asyncio.run(internal.chat_once(app, user_id, ws, target["name"], list(turns), max_tokens=500, guard=True))
    return out.content.strip(), out.cost_micro


def _emit_turn(ws: str, session_id: str, run_id: str, name: str, user_text: str, answer: str, started_ns: int, ended_ns: int, error: str | None) -> None:
    if not get_settings().genai_enabled:
        return
    try:
        from pycaret_server.genai.ingest import ingest
        from pycaret_server.genai.otlp import RawSpan
        from pycaret_server.genai.tracer import new_span_id, new_trace_id
        from pycaret_server.llm_endpoints.core import session_factory

        sp = RawSpan(
            trace_id=new_trace_id(), span_id=new_span_id(), parent_span_id=None, name=f"simulated turn: {name}"[:200],
            start_ns=started_ns, end_ns=max(ended_ns, started_ns),
            attributes={
                "mymlflow.span.kind": "chain", "mymlflow.input": user_text, "mymlflow.output": answer,
                "session.id": session_id, "mymlflow.tag.simulation": run_id[:36],
            },
            status_code=2 if error else 1, status_message=error or "", resource={"service.name": "mymlflow-simulation"},
        )  # fmt: skip
        with session_factory()() as db:
            ingest(db, ws, [sp], source="platform")
    except Exception:  # noqa: BLE001 - tracing never fails a run
        _log.exception("could not store a simulated turn")


def validate_simulation(cfg: dict[str, Any], max_turns: int, max_scenarios: int) -> dict[str, Any]:
    t = cfg.get("target")
    if not isinstance(t, dict) or t.get("kind") not in ("endpoint", "pipeline") or not isinstance(t.get("name"), str) or not t["name"].strip():
        raise ApiError(422, "ragops_simulation_invalid", "choose what to talk to: an endpoint or a pipeline")
    sc = cfg.get("scenarios")
    if not isinstance(sc, list) or not sc or len(sc) > max_scenarios:
        raise ApiError(422, "ragops_simulation_invalid", f"give 1 to {max_scenarios} scenarios", max_scenarios=max_scenarios)
    clean = []
    for s in sc:
        if not isinstance(s, dict) or not isinstance(s.get("goal"), str) or not s["goal"].strip():
            raise ApiError(422, "ragops_simulation_invalid", "every scenario needs a goal")
        clean.append(
            {
                "goal": s["goal"].strip()[:500],
                "persona": str(s.get("persona") or "")[:300] or None,
                "opening": str(s.get("opening") or "").strip()[:600] or None,
            }
        )
    turns = cfg.get("max_turns", 4)
    if isinstance(turns, bool) or not isinstance(turns, int) or not 1 <= turns <= max_turns:
        raise ApiError(422, "ragops_simulation_invalid", f"max_turns must be from 1 to {max_turns}", max_turns=max_turns)
    sim = cfg.get("simulator_endpoint")
    if not isinstance(sim, str) or not sim.strip():
        raise ApiError(422, "ragops_simulation_invalid", "choose the endpoint that plays the user")
    j = cfg.get("judge")
    judge = None
    if j:
        if not isinstance(j, dict) or not isinstance(j.get("endpoint"), str):
            raise ApiError(422, "ragops_simulation_invalid", "the judge needs an endpoint")
        judge = {"endpoint": j["endpoint"], "rubrics": validate_rubrics(j.get("rubrics") or ["resolution", "coherence"])}
    return {
        "target": {"kind": t["kind"], "name": t["name"].strip()},
        "scenarios": clean,
        "max_turns": turns,
        "simulator_endpoint": sim.strip(),
        "judge": judge,
        "emit_traces": bool(cfg.get("emit_traces", True)),
    }


def run_simulation(app: Any, run_id: str) -> None:
    ctx = runs.start(run_id)
    if ctx is None:
        return
    cfg, ws, user_id, budget = ctx["config"], ctx["workspace_id"], ctx["user_id"] or "", ctx["budget"]
    spent = done = failed = 0
    stopped: str | None = None
    out_items: list[dict[str, Any]] = []
    judge_cfg = cfg.get("judge")
    for i, sc in enumerate(cfg["scenarios"]):
        if runs.status_of(run_id) == "cancelled":
            stopped = "cancelled"
            break
        if spent >= budget:
            stopped = "ragops_run_budget_reached"
            break
        sid = f"sim-{run_id[:8]}-{i + 1}"
        turns: list[dict[str, str]] = []
        item: dict[str, Any] = {"session_id": sid, "goal": sc["goal"], "turns": turns, "ended": "max_turns", "scores": {}}
        try:
            for t in range(cfg["max_turns"]):
                if t == 0 and sc.get("opening"):
                    utext: str | None = sc["opening"]
                else:
                    utext, c = _sim_user_turn(app, user_id, ws, cfg["simulator_endpoint"], sc, turns)
                    spent += c
                if utext is None:
                    item["ended"] = "goal"
                    break
                turns.append({"role": "user", "content": utext})
                t0 = time.time_ns()
                try:
                    reply, c = _target_reply(app, user_id, ws, cfg["target"], turns)
                    err = None
                except ApiError as e:
                    if e.code == "llm_budget_exceeded":
                        raise
                    reply, c, err = "", 0, e.code
                spent += c
                turns.append({"role": "assistant", "content": reply or f"[{err}]"})
                if cfg.get("emit_traces"):
                    _emit_turn(ws, sid, run_id, cfg["target"]["name"], utext, reply, t0, time.time_ns(), err)
                if err:
                    item["ended"] = err
                    break
                if spent >= budget:
                    item["ended"] = "budget"
                    break
            if judge_cfg and turns:
                text = transcript_text([
                    {"user": a["content"], "assistant": b["content"]} for a, b in zip(turns[::2], turns[1::2], strict=False)
                ])
                last = turns[-1]["content"] if turns[-1]["role"] == "assistant" else ""
                for name, rubric in _rubric_list(judge_cfg):
                    v, c = judges.verdict(app, user_id, ws, judge_cfg["endpoint"], rubric, text, None, last)
                    spent += c
                    _store_score(ws, sid, run_id, name, v[0] if v else None, v[1] if v else None, len(turns) // 2,
                                 None if v else "judge_invalid")  # fmt: skip
                    item["scores"][name] = {"score": v[0], "reason": v[1]} if v else {"score": None, "error": "judge_invalid"}
            done += 1
        except ApiError as e:
            item["ended"], item["error"] = "error", e.code
            failed += 1
            if e.code == "llm_budget_exceeded":
                stopped = "llm_budget_exceeded"
        out_items.append(item)
        runs.progress(run_id, done, failed, spent)
        if stopped:
            break
    metrics: dict[str, Any] = {
        "scenarios": len(out_items),
        "avg_turns": round(sum(len(i["turns"]) // 2 for i in out_items) / len(out_items), 2) if out_items else 0,
        "goal_reached": sum(1 for i in out_items if i["ended"] == "goal"),
    }
    if judge_cfg:
        for name, _r in _rubric_list(judge_cfg):
            vals = [i["scores"][name]["score"] for i in out_items if i["scores"].get(name, {}).get("score") is not None]
            if vals:
                metrics[name] = round(sum(vals) / len(vals), 4)
    state, err = runs.final_state(done, failed, stopped)
    runs.finish(run_id, state, err, {"metrics": metrics, "items": out_items}, done, failed, spent)

