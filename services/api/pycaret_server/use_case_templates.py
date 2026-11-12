"""Curated, versioned use-case templates for the template gallery.

Each template points at a dataset bundled under ``<repo>/datasets/`` and
carries a ready-made pipeline: task, target column, recommended algorithms
and preprocessing defaults. The registry is plain data; the routes live in
``pycaret_server.api.use_case_templates``.

Bump ``version`` whenever a template's content changes, so clients can tell
which revision created a pipeline.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class UseCaseTemplate:
    """One gallery entry.

    Parameters
    ----------
    id : str
        Stable slug, used in URLs.
    version : int
        Revision of this template's content.
    title : str
        Short display name.
    description : str
        One-line summary shown on the card.
    task : str
        ``classification``, ``regression`` or ``clustering``.
    sample_dataset : str
        Name of a bundled sample in ``datasets/index.csv``.
    target : str or None
        Target column; ``None`` for unsupervised tasks.
    algorithms : tuple of str
        Recommended model ids for ``task``.
    steps : tuple of dict
        Default preprocessing steps (Pipeline Studio step schema).
    """

    id: str
    version: int
    title: str
    description: str
    task: str
    sample_dataset: str
    target: str | None
    algorithms: tuple[str, ...]
    steps: tuple[dict[str, Any], ...] = field(default_factory=tuple)

    def model_selection(self) -> dict[str, Any]:
        """Model selection in the ``models`` list form used by Pipeline Studio."""
        return {"models": [{"id": m, "mode": "auto", "params": {}} for m in self.algorithms]}

    def steps_list(self) -> list[dict[str, Any]]:
        """Fresh copies of the default steps, safe to persist."""
        return [
            {**s, "columns": list(s["columns"]), "params": dict(s["params"])} for s in self.steps
        ]


def _step(step_id: str, kind: str, columns: list[str], **params: Any) -> dict[str, Any]:
    return {"id": step_id, "type": kind, "columns": columns, "params": params, "enabled": True}


TEMPLATES: tuple[UseCaseTemplate, ...] = (
    UseCaseTemplate(
        id="churn-prediction",
        version=1,
        title="Churn prediction",
        description="Predict which employees are likely to leave, a stand-in for customer churn.",
        task="classification",
        sample_dataset="employee",
        target="left",
        algorithms=("lr", "rf", "gbc"),
        steps=(
            _step("one-hot", "one_hot_encoding", ["department", "salary"]),
            _step(
                "scale",
                "standard_scaler",
                [
                    "satisfaction_level",
                    "last_evaluation",
                    "number_project",
                    "average_montly_hours",
                    "time_spend_company",
                ],
            ),
        ),
    ),
    UseCaseTemplate(
        id="price-regression",
        version=1,
        title="Price regression",
        description="Estimate diamond prices from carat weight, cut, colour and clarity.",
        task="regression",
        sample_dataset="diamond",
        target="Price",
        algorithms=("lr", "rf", "gbr"),
        steps=(
            _step(
                "one-hot",
                "one_hot_encoding",
                ["Cut", "Color", "Clarity", "Polish", "Symmetry", "Report"],
            ),
            _step("scale", "standard_scaler", ["Carat Weight"]),
        ),
    ),
    UseCaseTemplate(
        id="fraud-risk",
        version=1,
        title="Fraud and risk detection",
        description="Flag risky accounts: predict credit-card payment default as a stand-in for fraud.",
        task="classification",
        sample_dataset="credit",
        target="default",
        algorithms=("lr", "rf", "gbc"),
        steps=(
            _step(
                "scale",
                "standard_scaler",
                ["LIMIT_BAL", "AGE"]
                + [f"BILL_AMT{i}" for i in range(1, 7)]
                + [f"PAY_AMT{i}" for i in range(1, 7)],
            ),
        ),
    ),
    UseCaseTemplate(
        id="customer-segmentation",
        version=1,
        title="Customer segmentation",
        description="Group customers by age, income, spending score and savings.",
        task="clustering",
        sample_dataset="jewellery",
        target=None,
        algorithms=("kmeans", "hclust"),
        steps=(_step("scale", "standard_scaler", ["Age", "Income", "SpendingScore", "Savings"]),),
    ),
)


def get_template(template_id: str) -> UseCaseTemplate | None:
    """Return the template with ``template_id`` or ``None``."""
    return next((t for t in TEMPLATES if t.id == template_id), None)
