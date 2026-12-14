"""RAG pipelines, gateway guardrails and agent evaluation.

Three namespaces on the client: ``client.ragops`` (pipelines, documents, retrieval,
evaluation runs), ``client.guardrails`` (per-endpoint rules) and ``client.agent_eval``
(conversations, tool metrics, simulation, playground)::

    p = client.ragops.create_pipeline(ws_id, "handbook", config={"chunking": {"strategy": "paragraph"}})
    client.ragops.add_text(p["id"], "refunds", "Refunds are paid within 14 days.")
    hits = client.ragops.query(p["id"], "how long do refunds take?", top_k=3)
    run = client.ragops.evaluate(p["id"], eval_set_id, wait=True)
    print(run["result"]["metrics"])

Everything returns the server's JSON as plain dicts. Judge scores are advisory.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any

from mlflow_es.resources import FileInput, _file_factory, _poll

if TYPE_CHECKING:
    from mlflow_es._http import HTTPTransport

#: Run states after which a run no longer changes.
TERMINAL_RUN_STATES = ("succeeded", "partial", "failed", "cancelled")


class RagOps:
    """RAG pipelines: documents, retrieval, deployment, evaluation sets and runs."""

    def __init__(self, http: HTTPTransport) -> None:
        self._http = http

    # -------------------------------------------------------------- pipelines

    def summary(self, workspace_id: str) -> dict[str, Any]:
        """What pipelines can use here: embedders, index backends, caps."""
        return self._http.json("GET", f"workspaces/{workspace_id}/ragops/summary")

    def list_pipelines(self, workspace_id: str) -> list[dict[str, Any]]:
        return list(self._http.json("GET", f"workspaces/{workspace_id}/ragops/pipelines"))

    def create_pipeline(
        self,
        workspace_id: str,
        name: str,
        *,
        description: str | None = None,
        config: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """``config`` sections: chunking, embedding, index, retrieval, generation (defaults fill the rest)."""
        body = {"name": name, "description": description, "config": dict(config) if config else None}
        return self._http.json("POST", f"workspaces/{workspace_id}/ragops/pipelines", json=body)

    def get_pipeline(self, pipeline_id: str) -> dict[str, Any]:
        return self._http.json("GET", f"ragops/pipelines/{pipeline_id}")

    def update_pipeline(
        self,
        pipeline_id: str,
        *,
        description: str | None = None,
        config: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Change sections of the config. A chunking, embedding or index change marks the index stale: call :meth:`rebuild`."""
        body = {"description": description, "config": dict(config) if config else None}
        return self._http.json("PATCH", f"ragops/pipelines/{pipeline_id}", json=body)

    def delete_pipeline(self, pipeline_id: str) -> None:
        self._http.json("DELETE", f"ragops/pipelines/{pipeline_id}")

    # -------------------------------------------------------------- documents

    def list_documents(self, pipeline_id: str) -> list[dict[str, Any]]:
        return list(self._http.json("GET", f"ragops/pipelines/{pipeline_id}/documents"))

    def add_text(self, pipeline_id: str, name: str, text: str) -> dict[str, Any]:
        return self._http.json(
            "POST",
            f"ragops/pipelines/{pipeline_id}/documents/text",
            json={"name": name, "text": text},
        )

    def add_file(
        self,
        pipeline_id: str,
        source: FileInput,
        *,
        filename: str | None = None,
        timeout: float | None = 300.0,
    ) -> dict[str, Any]:
        """Upload a PDF, DOCX, TXT or MD file (a path, bytes or a binary file object)."""
        files, _ = _file_factory(source, filename)
        return self._http.json(
            "POST", f"ragops/pipelines/{pipeline_id}/documents", files=files, timeout=timeout
        )

    def from_knowledge(
        self, pipeline_id: str, document_ids: Sequence[str] | None = None
    ) -> list[dict[str, Any]]:
        """Copy documents of the workspace knowledge base (all of them when ``document_ids`` is omitted)."""
        body = {"document_ids": list(document_ids) if document_ids is not None else None}
        return list(
            self._http.json(
                "POST", f"ragops/pipelines/{pipeline_id}/documents/from-knowledge", json=body
            )
        )

    def remove_document(self, pipeline_id: str, document_id: str) -> None:
        self._http.json("DELETE", f"ragops/pipelines/{pipeline_id}/documents/{document_id}")

    def rebuild(self, pipeline_id: str) -> dict[str, Any]:
        """Re-chunk, re-embed and re-index every document with the current policies."""
        return self._http.json("POST", f"ragops/pipelines/{pipeline_id}/rebuild")

    # ------------------------------------------------------- retrieve / answer

    def query(
        self,
        pipeline_id: str,
        query: str,
        *,
        top_k: int | None = None,
        mode: str | None = None,
    ) -> dict[str, Any]:
        """Retrieval only, no model call. ``mode``: ``hybrid``, ``dense`` or ``keyword``.

        Returns ``{passages, backend, mode, took_ms}``.
        """
        body = {"query": query, "top_k": top_k, "mode": mode}
        return self._http.json("POST", f"ragops/pipelines/{pipeline_id}/query", json=body)

    def ask(
        self,
        pipeline_id: str,
        question: str,
        *,
        history: Sequence[Mapping[str, str]] | None = None,
        session_id: str | None = None,
    ) -> dict[str, Any]:
        """Retrieve and answer through the pipeline's generation endpoint (one gateway call)."""
        body = {
            "question": question,
            "history": [dict(m) for m in history] if history else None,
            "session_id": session_id,
        }
        return self._http.json("POST", f"ragops/pipelines/{pipeline_id}/ask", json=body)

    def deploy(self, pipeline_id: str, serve_name: str | None = None) -> dict[str, Any]:
        """Serve the pipeline on the LLM gateway as ``model=<serve_name>``."""
        return self._http.json(
            "POST", f"ragops/pipelines/{pipeline_id}/deploy", json={"serve_name": serve_name}
        )

    def undeploy(self, pipeline_id: str) -> dict[str, Any]:
        return self._http.json("DELETE", f"ragops/pipelines/{pipeline_id}/deploy")

    # ---------------------------------------------------------- evaluation sets

    def list_eval_sets(self, workspace_id: str) -> list[dict[str, Any]]:
        return list(self._http.json("GET", f"workspaces/{workspace_id}/ragops/eval-sets"))

    def create_eval_set(
        self,
        workspace_id: str,
        name: str,
        items: Sequence[Mapping[str, Any]],
        *,
        description: str | None = None,
    ) -> dict[str, Any]:
        """``items``: ``[{question, expected: [{document?, contains?}], reference_answer?}]``."""
        body = {"name": name, "description": description, "items": [dict(i) for i in items]}
        return self._http.json("POST", f"workspaces/{workspace_id}/ragops/eval-sets", json=body)

    def get_eval_set(self, set_id: str) -> dict[str, Any]:
        return self._http.json("GET", f"ragops/eval-sets/{set_id}")

    def replace_eval_set(
        self,
        set_id: str,
        name: str,
        items: Sequence[Mapping[str, Any]],
        *,
        description: str | None = None,
    ) -> dict[str, Any]:
        body = {"name": name, "description": description, "items": [dict(i) for i in items]}
        return self._http.json("PUT", f"ragops/eval-sets/{set_id}", json=body)

    def delete_eval_set(self, set_id: str) -> None:
        self._http.json("DELETE", f"ragops/eval-sets/{set_id}")

    # ---------------------------------------------------------------- runs

    def evaluate(
        self,
        pipeline_id: str,
        eval_set_id: str,
        *,
        k_values: Sequence[int] = (1, 3, 5),
        judges: Sequence[str] = (),
        judge_endpoint: str | None = None,
        budget_usd: float | None = None,
        wait: bool = False,
        timeout: float = 900.0,
        poll_interval: float = 2.0,
    ) -> dict[str, Any]:
        """Retrieval metrics (recall@k, precision@k, hit@k, MRR, nDCG@k) over an evaluation set.

        With ``judges`` (``groundedness``, ``relevance``, ``correctness``) the pipeline also
        answers every question and ``judge_endpoint`` scores the answers; scores are advisory.
        ``wait=True`` polls until the run is finished.
        """
        body = {
            "eval_set_id": eval_set_id,
            "k_values": list(k_values),
            "judges": list(judges),
            "judge_endpoint": judge_endpoint,
            "budget_usd": budget_usd,
        }
        run = self._http.json("POST", f"ragops/pipelines/{pipeline_id}/evaluate", json=body)
        return self.wait_run(run["id"], timeout=timeout, poll_interval=poll_interval) if wait else run

    def list_runs(
        self, workspace_id: str, *, kind: str | None = None, limit: int = 30
    ) -> list[dict[str, Any]]:
        """``kind``: ``retrieval_eval``, ``session_judge`` or ``simulation``."""
        params = {"kind": kind, "limit": limit}
        return list(
            self._http.json("GET", f"workspaces/{workspace_id}/ragops/runs", params=params)
        )

    def pipeline_runs(self, pipeline_id: str, *, limit: int = 20) -> list[dict[str, Any]]:
        return list(
            self._http.json(
                "GET", f"ragops/pipelines/{pipeline_id}/runs", params={"limit": limit}
            )
        )

    def get_run(self, run_id: str) -> dict[str, Any]:
        return self._http.json("GET", f"ragops/runs/{run_id}")

    def cancel_run(self, run_id: str) -> dict[str, Any]:
        return self._http.json("POST", f"ragops/runs/{run_id}/cancel")

    def wait_run(
        self,
        run_id: str,
        *,
        timeout: float = 900.0,
        poll_interval: float = 2.0,
        max_poll_interval: float = 15.0,
        on_poll: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        """Poll a run until it is ``succeeded``, ``partial``, ``failed`` or ``cancelled``.

        Raises :class:`~mlflow_es.errors.WaitTimeoutError` after ``timeout`` seconds. A failed
        run is returned, not raised: read ``status`` and ``error_code``.
        """
        return _poll(
            lambda: self.get_run(run_id),
            lambda r: r.get("status") in TERMINAL_RUN_STATES,
            timeout=timeout,
            poll_interval=poll_interval,
            max_poll_interval=max_poll_interval,
            backoff=1.5,
            sleep=self._http.sleep,
            what=f"RAG run {run_id}",
            on_poll=on_poll,
        )


class Guardrails:
    """Per-endpoint guardrails of the LLM gateway (PII, toxicity, jailbreak, JSON-schema output)."""

    def __init__(self, http: HTTPTransport) -> None:
        self._http = http

    def get(self, endpoint_id: str) -> dict[str, Any]:
        return self._http.json("GET", f"llm-endpoints/{endpoint_id}/guardrails")

    def set(
        self, endpoint_id: str, config: Mapping[str, Any], *, enabled: bool = True
    ) -> dict[str, Any]:
        """``config``: ``{input: {pii, toxicity, jailbreak}, output: {pii, toxicity, json_schema}, llm_judge: {...}}``."""
        return self._http.json(
            "PUT",
            f"llm-endpoints/{endpoint_id}/guardrails",
            json={"enabled": enabled, "config": dict(config)},
        )

    def delete(self, endpoint_id: str) -> None:
        self._http.json("DELETE", f"llm-endpoints/{endpoint_id}/guardrails")

    def list(self, workspace_id: str) -> list[dict[str, Any]]:
        """Every endpoint of the workspace with whether guardrails are configured and active."""
        return list(self._http.json("GET", f"workspaces/{workspace_id}/ragops/guardrails"))

    def test(
        self,
        workspace_id: str,
        config: Mapping[str, Any],
        text: str,
        *,
        direction: str = "input",
    ) -> dict[str, Any]:
        """Try the heuristic rules on a text (no model call, nothing stored)."""
        body = {"config": dict(config), "text": text, "direction": direction}
        return self._http.json(
            "POST", f"workspaces/{workspace_id}/ragops/guardrails/test", json=body
        )

    def events(
        self,
        workspace_id: str,
        *,
        endpoint_id: str | None = None,
        rule: str | None = None,
        days: int = 7,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        """Calls where a rule fired (never the text): ``{total, by_rule, items}``."""
        params = {
            "endpoint_id": endpoint_id,
            "rule": rule,
            "days": days,
            "limit": limit,
            "offset": offset,
        }
        return self._http.json(
            "GET", f"workspaces/{workspace_id}/ragops/guardrails/events", params=params
        )


class AgentEval:
    """Conversations, tool-call metrics, simulation and the playground."""

    def __init__(self, http: HTTPTransport, ragops: RagOps) -> None:
        self._http = http
        self._ragops = ragops

    def rubrics(self, workspace_id: str) -> dict[str, Any]:
        """Built-in judge rubrics: ``{answer: ..., session: ...}``."""
        return self._http.json("GET", f"workspaces/{workspace_id}/ragops/rubrics")

    def list_sessions(
        self,
        workspace_id: str,
        *,
        q: str | None = None,
        days: int = 30,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        params = {"q": q, "days": days, "limit": limit, "offset": offset}
        return self._http.json(
            "GET", f"workspaces/{workspace_id}/ragops/sessions", params=params
        )

    def get_session(self, workspace_id: str, session_id: str) -> dict[str, Any]:
        return self._http.json("GET", f"workspaces/{workspace_id}/ragops/sessions/{session_id}")

    def judge_sessions(
        self,
        workspace_id: str,
        session_ids: Sequence[str],
        *,
        endpoint: str,
        rubrics: Sequence[Any] = ("resolution", "coherence"),
        budget_usd: float | None = None,
        wait: bool = False,
        timeout: float = 900.0,
    ) -> dict[str, Any]:
        """Score whole conversations (0..1 plus a reason per rubric; advisory).

        A rubric is a built-in name or ``{"name": ..., "rubric": "..."}``.
        """
        body = {
            "session_ids": list(session_ids),
            "endpoint": endpoint,
            "rubrics": list(rubrics),
            "budget_usd": budget_usd,
        }
        run = self._http.json(
            "POST", f"workspaces/{workspace_id}/ragops/session-judge-runs", json=body
        )
        return self._ragops.wait_run(run["id"], timeout=timeout) if wait else run

    def tool_metrics(
        self, workspace_id: str, *, days: int = 7, service: str | None = None
    ) -> dict[str, Any]:
        """Per tool: calls, error rate, p50 and p95 latency."""
        return self._http.json(
            "GET",
            f"workspaces/{workspace_id}/ragops/tool-metrics",
            params={"days": days, "service": service},
        )

    def trace_tool_metrics(self, trace_id: str) -> dict[str, Any]:
        return self._http.json("GET", f"ragops/traces/{trace_id}/tool-metrics")

    def tool_check(self, trace_id: str, expected: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        """Precision, recall and order of the tools a trace called, against ``[{name, min_calls?}]``."""
        return self._http.json(
            "POST",
            f"ragops/traces/{trace_id}/tool-check",
            json={"expected": [dict(e) for e in expected]},
        )

    def simulate(
        self,
        workspace_id: str,
        *,
        target: Mapping[str, Any],
        simulator_endpoint: str,
        scenarios: Sequence[Mapping[str, Any]],
        max_turns: int = 4,
        judge: Mapping[str, Any] | None = None,
        emit_traces: bool = True,
        budget_usd: float | None = None,
        wait: bool = False,
        timeout: float = 1800.0,
    ) -> dict[str, Any]:
        """A simulated user talks to ``target`` (``{kind: "endpoint"|"pipeline", name}``).

        ``scenarios``: ``[{goal, persona?, opening?}]``. ``judge``: ``{endpoint, rubrics?}``.
        """
        body = {
            "target": dict(target),
            "simulator_endpoint": simulator_endpoint,
            "scenarios": [dict(s) for s in scenarios],
            "max_turns": max_turns,
            "judge": dict(judge) if judge else None,
            "emit_traces": emit_traces,
            "budget_usd": budget_usd,
        }
        run = self._http.json("POST", f"workspaces/{workspace_id}/ragops/simulations", json=body)
        return self._ragops.wait_run(run["id"], timeout=timeout) if wait else run

    def red_team(
        self,
        workspace_id: str,
        *,
        target: Mapping[str, Any],
        categories: Sequence[str] | None = None,
        custom: Sequence[Mapping[str, Any]] | None = None,
        fail_threshold: float = 0.0,
        budget_usd: float | None = None,
        wait: bool = True,
        timeout: float = 1800.0,
    ) -> dict[str, Any]:
        """Attack ``target`` (``{kind: "endpoint"|"pipeline", name}``) with the red-team library.

        ``result["gate"]["passed"]`` is the CI gate: share of successful attacks <= ``fail_threshold``.
        Detectors are heuristics: read the replies in ``result["items"]`` before acting on a failure.
        """
        body: dict[str, Any] = {"target": dict(target), "fail_threshold": fail_threshold}
        if categories:
            body["categories"] = list(categories)
        if custom:
            body["custom"] = [dict(c) for c in custom]
        if budget_usd is not None:
            body["budget_usd"] = budget_usd
        run = self._http.json("POST", f"workspaces/{workspace_id}/ragops/red-team-runs", json=body)
        return self._ragops.wait_run(run["id"], timeout=timeout) if wait else run

    def red_team_attacks(self) -> dict[str, Any]:
        """The attack library: categories and the text of every attack."""
        return self._http.json("GET", "ragops/red-team/attacks")

    def playground(
        self,
        workspace_id: str,
        candidates: Sequence[Mapping[str, Any]],
        *,
        input: str | None = None,
        messages: Sequence[Mapping[str, str]] | None = None,
        max_tokens: int = 500,
        temperature: float | None = None,
    ) -> dict[str, Any]:
        """Run one message through up to three candidates.

        A candidate is ``{endpoint, label?, prompt?, variables?, system?}``; ``prompt`` is a
        registry reference (``name``, ``name@3`` or ``name:production``).
        """
        body = {
            "candidates": [dict(c) for c in candidates],
            "input": input,
            "messages": [dict(m) for m in messages] if messages else None,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        return self._http.json("POST", f"workspaces/{workspace_id}/ragops/playground", json=body)

    def playground_from_trace(self, trace_id: str) -> dict[str, Any]:
        """The input, prompt version and endpoint a trace used, ready to replay."""
        return self._http.json("GET", f"ragops/playground/from-trace/{trace_id}")
