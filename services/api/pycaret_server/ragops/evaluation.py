"""Retrieval evaluation of a pipeline over an eval set, with optional judges (groundedness, ...).

Retrieval metrics are deterministic and cost nothing. Judges (and the answers they judge) go through
the gateway, so they use the chosen endpoints' budgets; the run's own budget stops it early (status
``partial``). A judge score is advisory and never changes the pipeline.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select

from pycaret_server.errors import ApiError
from pycaret_server.ragops import generation, judges, metrics, runs, service
from pycaret_server.ragops.models import RagEvalSet, RagPipeline

_log = logging.getLogger(__name__)
MAX_STORED_ITEMS = 500


def validate_items(items: Any, max_items: int) -> list[dict[str, Any]]:
    if not isinstance(items, list) or not items:
        raise ApiError(422, "ragops_eval_items_invalid", "add at least one question")
    if len(items) > max_items:
        raise ApiError(422, "ragops_eval_limit_exceeded", f"an eval set holds {max_items} questions at most", max_items=max_items)
    out = []
    for it in items:
        if not isinstance(it, dict) or not isinstance(it.get("question"), str) or not it["question"].strip():
            raise ApiError(422, "ragops_eval_items_invalid", "every item needs a question")
        exp = it.get("expected") or []
        if not isinstance(exp, list) or len(exp) > 10:
            raise ApiError(422, "ragops_eval_items_invalid", "expected must be a list of up to 10 matchers")
        clean_exp = []
        for e in exp:
            if not isinstance(e, dict) or not (e.get("document") or e.get("contains")):
                raise ApiError(422, "ragops_eval_items_invalid", "each expected matcher needs a document or a text to contain")
            clean_exp.append(
                {k: str(e[k])[:500] for k in ("document", "contains") if e.get(k)}
            )
        ref = it.get("reference_answer")
        out.append(
            {
                "question": it["question"].strip()[:1000],
                "expected": clean_exp,
                "reference_answer": str(ref)[:2000] if ref else None,
            }
        )
    return out


def run_retrieval(app: Any, run_id: str) -> None:
    ctx = runs.start(run_id)
    if ctx is None:
        return
    cfg, ws, user_id, budget = ctx["config"], ctx["workspace_id"], ctx["user_id"], ctx["budget"]
    ks = tuple(cfg["k_values"])
    judge_names: list[str] = list(cfg.get("judges") or [])
    judge_ep: str | None = cfg.get("judge_endpoint")
    with runs.session() as db:
        p = db.get(RagPipeline, ctx["pipeline_id"])
        es = db.get(RagEvalSet, cfg["eval_set_id"])
        if p is None or es is None:
            runs.finish(run_id, "failed", "ragops_pipeline_not_found" if p is None else "ragops_eval_set_not_found")
            return
        items = list(es.items)
        pipeline_view = {"id": p.id, "name": p.name}
    rows: list[dict[str, Any]] = []
    metric_rows: list[dict[str, Any]] = []
    spent = done = failed = 0
    stopped: str | None = None
    for it in items:
        if runs.status_of(run_id) == "cancelled":
            stopped = "cancelled"
            break
        if judge_names and spent >= budget:
            stopped = "ragops_run_budget_reached"
            break
        row: dict[str, Any] = {"question": it["question"]}
        try:
            with runs.session() as db:
                p = db.get(RagPipeline, ctx["pipeline_id"])
                res = service.retrieve(db, p, it["question"], app=app, user_id=user_id, top_k=max(ks))
                if judge_names:
                    msgs, used, _ref = generation.build_messages(db, p, it["question"], res.passages)
        except ApiError as e:
            failed += 1
            row["error"] = e.code
            rows.append(row)
            runs.progress(run_id, done, failed, spent)
            if e.code in ("ragops_pipeline_not_ready", "ragops_pipeline_not_found"):
                stopped = e.code
                break
            continue
        row["retrieved"] = [
            {"document": ps["document"], "chunk_id": ps["chunk_id"], "score": ps["score"]} for ps in res.passages
        ]
        if it["expected"]:
            m = metrics.item_metrics(it["expected"], res.passages, ks)
            metric_rows.append(m)
            row.update({"first_rank": m["first_rank"], "hit": m[f"hit@{max(ks)}"] == 1.0, "rr": round(m["rr"], 4)})
        if judge_names:
            try:
                spent += _judge_item(app, user_id, ws, p_cfg=(cfg, ctx["pipeline_id"]), it=it, res=res, msgs=msgs, used=used,
                                     judge_names=judge_names, judge_ep=judge_ep, row=row)  # fmt: skip
            except ApiError as e:
                if e.code == "llm_budget_exceeded":
                    stopped = "llm_budget_exceeded"
                    rows.append(row)
                    break
                row["judge_error"] = e.code
                failed += 1
        done += 1
        rows.append(row)
        runs.progress(run_id, done, failed, spent)
    result: dict[str, Any] = {
        "pipeline": pipeline_view,
        "k_values": list(ks),
        "metrics": metrics.aggregate(metric_rows, ks),
        "items": rows[:MAX_STORED_ITEMS],
    }
    for name in judge_names:
        vals = [r["judges"][name]["score"] for r in rows if name in (r.get("judges") or {}) and r["judges"][name].get("score") is not None]
        result["metrics"][name] = round(sum(vals) / len(vals), 4) if vals else None
    state, err = runs.final_state(done, failed, stopped)
    runs.finish(run_id, state, err, result, done, failed, spent)


def _judge_item(
    app: Any, user_id: str, ws: str, *, p_cfg: tuple[dict[str, Any], str], it: dict[str, Any], res: Any,
    msgs: list[dict[str, str]], used: list[dict[str, Any]], judge_names: list[str], judge_ep: str | None,
    row: dict[str, Any],
) -> int:  # fmt: skip
    """Answer the question through the pipeline and judge the answer; returns the cost in micro-USD."""
    cfg, pipeline_id = p_cfg
    spent = 0
    with runs.session() as db:
        p = db.get(RagPipeline, pipeline_id)
        gen = generation.generate(app, user_id, p, msgs, used, guard=False)
    spent += int(gen["cost_usd"] * 1_000_000)
    row["answer"] = gen["answer"][:1500]
    ctx_text = "\n\n".join(f"[{u['n']}] {u['document']}: {u['text']}" for u in used)[:5000]
    inp = f"Question: {it['question']}\n\nContext passages:\n{ctx_text}"
    row["judges"] = {}
    for name in judge_names:
        if name == "correctness" and not it.get("reference_answer"):
            continue
        rubric = judges.ANSWER_RUBRICS[name]
        v, cost = judges.verdict(app, user_id, ws, judge_ep or "", rubric, inp, it.get("reference_answer"), gen["answer"])
        spent += cost
        row["judges"][name] = {"score": v[0], "reason": v[1]} if v else {"score": None, "reason": "judge_invalid"}
    return spent
