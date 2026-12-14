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
    "_deny",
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
    "MetricExprError",
    "StepError",
    "TargetError",
    "EdgeError",
    "TransformError",
    "RefError",
    "InteropError",
    "AgentError",
    "SourceError",
    "sink_error",
    "WriteFrameError",
}
#: Codes raised through constants / subclasses the scan cannot see literally.
NON_LITERAL = {"UNVERIFIED_CODE": "email_unverified"}
EXTRA = {
    # collab-notebooks: sent on the co-editing socket, never raised as an ApiError.
    "collab_bad_frame": "The live connection sent something this server does not understand.",
    "collab_frame_too_large": "That edit is too large for one live message. Save a version and reload.",
    "collab_ticket_invalid": "The live co-editing ticket is missing or expired. Reconnecting will fetch a new one.",
    "collab_rooms_full": "Too many notebooks are open for co-editing right now. Try again in a few minutes.",
    "collab_room_full": "This notebook already has the most people it allows. Ask someone to leave and try again.",
    "collab_access_revoked": "Your access to this notebook was removed.",
    # rag-connectors: stored on a source item / run (``ragops_source_items.error_code``), never raised.
    "ragops_source_noindex": "The page asks not to be indexed and was skipped.",
    "ragops_source_crashed": "The sync was interrupted. Run it again.",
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
    # Managed compute (``compute/``): why pool work or a local trial failed, stored on the
    # job / trial, never raised as an ApiError.
    "training_node_preempted": "A node of the training job was preempted (spot reclaim or eviction).",
    "compute_pool_queue_timeout": "No node of the compute pool was free in time.",
    "trial_memory_limit": "The trial used more memory than its project allows.",
    "trial_slot_timeout": "The project already ran its maximum number of trials at once for too long.",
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
    # Second sign-in step refusals: ``mfa.MfaError`` codes forwarded by ``api/mfa._refused``.
    "mfa_code_invalid": "That code is not valid. Check the time on your phone and try again.",
    "mfa_token_invalid": "The sign-in step expired or is not valid. Sign in again.",
    "mfa_token_expired": "The sign-in step expired. Sign in again.",
    "webauthn_invalid": "The security key answer could not be verified.",
    "webauthn_unsupported_key": "This security key uses a type of key we do not support.",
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
    # agents-ship: stored on an evaluation step / evaluation run, never raised as an ApiError.
    "agent_eval_simulated": "Evaluation run: this action was recorded but not executed.",
    "agent_eval_failed": "The evaluation could not be scored because of an unexpected error.",
    # ops-fleet: why one target of a batch action was skipped or failed: stored in the batch's
    # ``results`` (``ops_fleet.actions``), never raised as an ApiError.
    "fleet_no_previous_model": "There is no previous model to go back to.",
    "fleet_target_not_deployment": "This action works on deployments, not runtimes.",
    "fleet_already_paused": "It is already paused.",
    "fleet_already_active": "It is already active.",
    "fleet_not_dedicated": "It does not run on a dedicated serving runtime.",
    "fleet_runtime_already_in_batch": "Its runtime is already in this batch.",
    "fleet_target_failed": "The action failed because of an unexpected error.",
    # Prediction sink: stored on the sink / destination row (``pred_sink.hooks`` / ``writeback``), never raised.
    "pred_sink_ingest_failed": "The latest predictions could not be added to the published table.",
    "pred_sink_write_failed": "The predictions could not be written to the database.",
    "plan_limit": None,  # PlanLimitExceeded builds its own message.
    "invalid_request": None,  # ``from_exception`` fallback for an exception with no code.,
    # Why a vision fine-tuning failed: stored on the record (``VisionFinetune.error_code``) from the job's result line.
    "vision_ft_failed": "The fine-tuning stopped because of an unexpected error.",
    "vision_ft_oom": "The GPU ran out of memory. Use a smaller batch or image size.",
    "vision_ft_cancelled": "The fine-tuning was cancelled.",
    "vision_ft_dependency_missing": "The compute agent lacks a library the fine-tuning needs.",
    "vision_dataset_invalid": "The image archive does not have the expected folders or annotations.",
    "hpo_no_launcher": "This study has no way to start jobs here.",
    "hpo_data_unavailable": "The data of this model could not be loaded.",
    "hpo_failed": "The study stopped because of an unexpected error.",
    "hpo_no_trial_succeeded": "No trial finished successfully.",
    "hpo_worker_lost": "The compute agent running the study stopped answering.",
    # Why a RAG / agent-evaluation run ended: stored on the run (``ragops_runs.error_code``).
    "ragops_run_crashed": "The run stopped because of an unexpected error.",
    "ragops_run_budget_reached": "The run stopped when its budget was used up. The results so far are kept.",
    "ragops_run_no_results": "The run finished without any result.",
    # Dataset contract violations: returned in the body of POST /data-contracts/check.
    "contract_column_missing": "A column required by the contract is missing from the data.",
    "contract_type_mismatch": "A column does not have the type the contract expects.",
    "contract_null_not_allowed": "A column that cannot be empty has empty cells.",
    "contract_out_of_range": "A column has values outside the range allowed by the contract.",
    "contract_unexpected_value": "A column has values that are not allowed by the contract.",
    "contract_dates_unparseable": "A date column has values that cannot be read as dates.",
    "contract_too_few_rows": "The data has fewer rows than the contract requires.",
    "contract_stale_data": "The newest date in the data is older than the contract allows.",
    "contract_too_many_rows": "The data has more rows than the contract allows.",
    "contract_volume_change": "The number of rows changed by more than the contract allows since the last check.",
    "contract_sla_missed": "The data was not brought up to date within the freshness limit of the contract.",
    "contract_unreadable": "The dataset could not be read for the check.",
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
