"""What the actions feature offers: triggers, destination kinds, placeholders, samples."""

from __future__ import annotations

from typing import Any

#: trigger -> short description (the web app has its own translated copy).
TRIGGERS = ("prediction.completed", "drift.alert", "retrain.finished", "deployment.error")

#: Webhook event type -> the trigger it feeds.
EVENT_TO_TRIGGER = {
    "prediction.completed": "prediction.completed",
    "drift.alert": "drift.alert",
    "retrain.decision": "retrain.finished",
    "prediction.failed": "deployment.error",
    "schedule.failed": "deployment.error",
}

# inbox-activity: Microsoft Teams (incoming webhook / Workflows) and PagerDuty (Events API v2).
KINDS = ("webhook", "zapier", "make", "n8n", "slack", "telegram", "email", "teams", "pagerduty")
#: Kinds that POST the signed JSON envelope.
JSON_KINDS = ("webhook", "zapier", "make", "n8n")
#: Kinds that get a signing secret generated when none is given.
SIGNED_KINDS = ("webhook", "n8n")

OPS = (">", ">=", "<", "<=", "==", "!=", "contains", "is_empty", "not_empty")
RETRAIN_OUTCOMES = ("promoted", "kept", "failed")

PLACEHOLDERS = ("rule", "deployment", "count", "threshold", "event", "link", "summary")

#: Message used when a rule has no template of its own.
DEFAULT_TEMPLATE = "{{rule}}: {{summary}} ({{deployment}}) {{link}}"

MAX_TEMPLATE_CHARS = 500
MAX_SAMPLE_ROWS = 10
CELL_CHARS = 80
MAX_COLUMNS = 30

RECIPES = {
    "zapier": {
        "host": "hooks.zapier.com",
        "steps": ["zapier_1", "zapier_2", "zapier_3", "zapier_4"],
    },
    "make": {"host": "hook.*.make.com", "steps": ["make_1", "make_2", "make_3", "make_4"]},
    "n8n": {"host": "your n8n host", "steps": ["n8n_1", "n8n_2", "n8n_3", "n8n_4"]},
}


def sample_data(trigger: str, *, rule_name: str, deployment_id: str, slug: str) -> dict[str, Any]:
    """A made-up event of ``trigger``: what "send test event" delivers (flagged ``test``)."""
    base: dict[str, Any] = {
        "test": True,
        "rule": {"id": "rule_sample", "name": rule_name},
        "event": trigger,
        "deployment": {"id": deployment_id, "slug": slug},
        "link": None,
    }
    if trigger == "prediction.completed":
        base.update(
            title=f"{rule_name}: 2 rows match",
            matched_rows=2,
            condition={"column": "probability_churn", "op": ">=", "value": 0.7, "min_rows": 1},
            summary={"rows_in": 120, "rows_matched": 7, "rows_out": 7},
            columns=["customer_id", "prediction", "probability_churn"],
            sample=[
                {"customer_id": "c-1042", "prediction": "churn", "probability_churn": 0.91},
                {"customer_id": "c-2210", "prediction": "churn", "probability_churn": 0.78},
            ],
            download_url=None,
        )
    elif trigger == "drift.alert":
        base.update(
            title=f"{rule_name}: drift detected",
            matched_rows=None,
            drift_score=0.31,
            max_psi=0.42,
            psi_threshold=0.25,
            breached_features=["age", "income"],
        )
    elif trigger == "retrain.finished":
        base.update(
            title=f"{rule_name}: retraining finished",
            matched_rows=None,
            status="promoted",
            primary_metric="f1",
            current_value=0.81,
            candidate_value=0.84,
            reason="The new model is better than the live one.",
        )
    else:
        base.update(
            title=f"{rule_name}: a deployment error",
            matched_rows=None,
            error_code="pred_prediction_failed",
            error="prediction failed: sample error",
        )
    return base
