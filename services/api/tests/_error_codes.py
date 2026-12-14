"""Scan the API source for every machine error ``code`` it can raise.

Shared by ``test_error_codes.py`` and the catalogue generator
(``python services/api/tests/_error_codes.py > ...``). A code is the second
argument of ``ApiError(status, code, message, **params)`` or the first of the
status helpers that wrap it. The English text is recovered from the message
argument: a plain string, or an f-string whose placeholders are matched to the
keyword params (``{x!r}`` becomes ``'{{x}}'``). Dynamic messages (``str(exc)``)
have no template: the web shows a generic text for them.
"""

from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

PKG = Path(__file__).resolve().parents[1] / "pycaret_server"
#: Wrappers whose first argument is the code and second the message.
HELPERS = {
    "_unprocessable",
    "_bad",
    "_too_large",
    "_forbidden",
    "_auth_error",
    "AnalysisProcedureError",
    "NormalizeError",
    "ImageError",
    "TextError",
    "RagError",
    "UrlImportError",
    "DataPrepError",
    "ScaleError",
    "SyntheticError",
    "OrdersError",
    "LabelingError",
    "ExplainError",
    "FormulaError",
    "StepError",
    "InteropError",
    "AgentError",
}
#: Codes raised through constants / subclasses the scan cannot see literally.
NON_LITERAL = {"UNVERIFIED_CODE": "email_unverified"}
EXTRA = {
    # Why a compute agent's job failed: stored on the trial (``params._error``) by
    # ``agents.service.fail_job``, never raised as an ApiError.
    "agent_lost": "The compute agent stopped responding, so this model was not trained.",
    "agent_offline": "The compute agent has been offline too long, so this model was not trained.",
    "agent_revoked": "The compute agent was removed, so this model was not trained.",
    "agent_job_timeout": "The compute agent took longer than the allowed time on this model.",
    "agent_failed": "The compute agent reported a failure while training this model.",
    # Only the parse child names these (``rag/parse_child.py``); the parent forwards the code.
    "rag_too_many_pages": "The document has more pages than allowed.",
    "rag_pdf_encrypted": "The PDF is password protected.",
    "rag_unsafe_archive": "The document looks unsafe and was refused.",
    "rag_parse_unavailable": "Reading this kind of file is not available on this server.",
    # Why a training job failed: stored on the job (``TrainingJob.error_code``) by
    # ``dltrain.jobs``, never raised as an ApiError.
    "training_command_failed": "The training command exited with an error.",
    "training_node_failed": "A node of the training job failed.",
    "training_node_lost": "A compute agent stopped responding during the training job.",
    "training_agent_revoked": "A compute agent of this job was removed.",
    "training_agent_offline": "A compute agent of this job has been offline too long.",
    "training_job_timeout": "The training job ran longer than its time limit.",
    "training_package_invalid": "The training job finished, but its model package is not valid.",
    "training_job_unusable": "The training job could not start on the compute agent.",
    # Stored as a rule's ``last_error`` / a trace verdict reason (``genai/online.py``), never raised.
    "genai_online_budget_reached": "The daily budget of this rule is used up. It resumes at 00:00 UTC.",
    "genai_online_cap_reached": "The daily limit of model-judged evaluations of this workspace is reached. It resumes at 00:00 UTC.",
    "genai_online_judge_failed": "The judge could not score the latest traces. Check the endpoint and its budget.",
    "genai_online_rule_stopped": "This rule was switched off.",
    # Stored on a batch / task row (``scale/batch.py``, ``scale/core.py``), never raised as an ApiError.
    "scale_batch_partitions_failed": "Some partitions failed. Resume the batch to retry them.",
    "scale_dataset_too_large_for_memory": "This dataset is too large to load into memory. Use a sample or out-of-core steps.",
    "scale_task_lease_expired": "A partition stopped reporting progress too many times.",
    # Stored on an agent run / step (``agent_runtime.executor``), never raised as an ApiError.
    "agent_cancelled": "The run was cancelled.",
    "agent_limit_steps": "The run reached its maximum number of steps.",
    "agent_limit_tool_calls": "The run reached its maximum number of tool calls.",
    "agent_limit_write_calls": "The run reached its maximum number of actions that change something.",
    "agent_limit_tokens": "The run used up its token budget.",
    "agent_limit_timeout": "The run took longer than its time limit.",
    "agent_tool_outcome_unknown": "The server stopped while an action was running, so its outcome is unknown. Check it before running the agent again.",
    "agent_initiator_unavailable": "The person who started this run no longer has an active account.",
    "agent_run_crashed": "The run stopped because of an unexpected error.",
    "agent_tool_not_allowed": "The agent asked for a tool it was not given.",
    "agent_tool_denied": "This tool is blocked for this agent.",
    "agent_tool_args_invalid": "The agent sent arguments that do not match the tool's schema.",
    "agent_output_invalid": "The final answer did not match the required format.",
    "agent_tool_rejected": "A person rejected this action.",
    "plan_limit": None,  # PlanLimitExceeded builds its own message.
    "invalid_request": None,  # ``from_exception`` fallback for an exception with no code.,
    "hpo_no_launcher": "This study has no way to start jobs here.",
    "hpo_data_unavailable": "The data of this model could not be loaded.",
    "hpo_failed": "The study stopped because of an unexpected error.",
    "hpo_no_trial_succeeded": "No trial finished successfully.",
    "hpo_worker_lost": "The compute agent running the study stopped answering.",
}
#: Errors raised with ``code=`` + params kwargs by the engine and the API domain
#: layer; the API forwards them (``errors.from_exception``). ``StepValidationError``
#: also sends ``step_id``; its message is the second positional argument.
CODED_RAISES = {
    "ConfigurationError": 0,
    "PyCaretError": 0,
    "TimeSeriesDataError": 0,
    "EnsembleRequestError": 0,
    "StepValidationError": 1,
    "PredictSchemaError": 0,
    "ModelFailure": 0,
    "BatchError": 0,
    "RunError": 0,
    "ActionError": 0,
    "QueryRejectedError": 0,
    "OnnxNotSupportedError": 0,
}
ENGINE = Path(__file__).resolve().parents[3] / "packages" / "engine" / "pycaret"


def _name(func: ast.expr) -> str | None:
    if isinstance(func, ast.Name):
        return func.id
    if (
        isinstance(func, ast.Attribute)
        and func.attr == "__init__"
        and isinstance(func.value, ast.Name)
    ):
        return func.value.id  # ``Base.__init__(self, ...)`` in a coded subclass
    return getattr(func, "attr", None)


def _template(msg: ast.expr, kw: dict[str, str]) -> str | None:
    if isinstance(msg, ast.Constant) and isinstance(msg.value, str):
        return msg.value
    if isinstance(msg, ast.JoinedStr):
        by_src = {src: k for k, src in kw.items()}
        out = ""
        for part in msg.values:
            if isinstance(part, ast.Constant):
                out += str(part.value)
                continue
            key = by_src.get(ast.unparse(part.value))
            if key is None:
                return None
            q = "'" if part.conversion == 114 else ""
            out += f"{q}{{{{{key}}}}}{q}"
        return out
    return None


def scan() -> dict[str, dict]:
    """``{code: {"template": str | None, "params": [..], "files": [..]}}``."""
    found: dict[str, dict] = {
        c: {"template": t, "params": [], "files": []} for c, t in EXTRA.items()
    }
    for path in sorted(PKG.rglob("*.py")):
        if "migrations" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = _name(node.func)
            if name == "ApiError" and len(node.args) >= 3:
                code_node, msg = node.args[1], node.args[2]
            elif name in HELPERS and len(node.args) >= 2:
                code_node, msg = node.args[0], node.args[1]
            elif name == "_perr" and len(node.args) >= 3:  # pipedag.spec: (errors, code, message)
                code_node, msg = node.args[1], node.args[2]
            else:
                continue
            if isinstance(code_node, ast.Name) and code_node.id == "code":
                continue  # a helper's own pass-through
            if isinstance(code_node, ast.Attribute) and code_node.attr == "code":
                continue  # re-raising another coded error (``exc.code``): its own site is scanned
            if isinstance(code_node, ast.Constant) and isinstance(code_node.value, str):
                code = code_node.value
            elif isinstance(code_node, ast.Name) and code_node.id in NON_LITERAL:
                code = NON_LITERAL[code_node.id]
            else:
                code = f"<non-literal {path.name}:{node.lineno}>"
            kw = {k.arg: ast.unparse(k.value) for k in node.keywords if k.arg}
            kw.pop("headers", None)
            if name in ("_perr", "StepError"):  # pipedag attaches the step id to what it stores
                kw["step_id"] = "step_id"
            tpl = _template(msg, kw)
            entry = found.setdefault(code, {"template": tpl, "params": sorted(kw), "files": []})
            if entry["template"] is None and tpl is not None:
                entry["template"] = tpl
            entry["params"] = sorted(set(entry["params"]) | set(kw))
            entry["files"].append(f"{path.relative_to(PKG).as_posix()}:{node.lineno}")
    return found


def scan_coded_raises() -> dict[str, dict]:
    """Codes carried by engine / domain errors: ``raise X(msg, code="...", **params)``."""
    found: dict[str, dict] = {}
    for root in (ENGINE, PKG):
        for path in sorted(root.rglob("*.py")):
            if "migrations" in path.parts or "tests" in path.parts:
                continue
            tree = ast.parse(path.read_text(encoding="utf8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                name = _name(node.func)
                if name not in CODED_RAISES:
                    continue
                code_kw = next((k for k in node.keywords if k.arg == "code"), None)
                if code_kw is None:
                    continue
                if not (
                    isinstance(code_kw.value, ast.Constant) and isinstance(code_kw.value.value, str)
                ):
                    code = f"<non-literal {path.name}:{node.lineno}>"
                else:
                    code = code_kw.value.value
                kw = {
                    k.arg: ast.unparse(k.value) for k in node.keywords if k.arg and k.arg != "code"
                }
                if name == "StepValidationError":
                    kw["step_id"] = "step_id"
                idx = CODED_RAISES[name]
                if isinstance(node.func, ast.Attribute):
                    idx += 1  # skip the explicit ``self``
                tpl = _template(node.args[idx], kw) if len(node.args) > idx else None
                entry = found.setdefault(code, {"template": tpl, "params": sorted(kw), "files": []})
                entry["params"] = sorted(set(entry["params"]) | set(kw))
                entry["files"].append(f"{path.relative_to(root.parent).as_posix()}:{node.lineno}")
    return found


def placeholders(text: str) -> set[str]:
    return set(re.findall(r"\{\{(\w+)\}\}", text))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    json.dump(scan(), sys.stdout, indent=1, ensure_ascii=False)
