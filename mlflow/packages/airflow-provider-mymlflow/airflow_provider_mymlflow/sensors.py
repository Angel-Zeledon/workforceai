"""``PyCaretRunSensor``: wait for a run started elsewhere (for example by a webhook trigger)."""

from __future__ import annotations

from typing import Any

from airflow_provider_mymlflow.hooks import PyCaretHook

try:
    from airflow.exceptions import AirflowException
    from airflow.sensors.base import BaseSensorOperator
except ImportError:  # pragma: no cover - exercised when Airflow is absent
    AirflowException = RuntimeError  # type: ignore[assignment,misc]

    class BaseSensorOperator:  # type: ignore[no-redef]
        template_fields: tuple[str, ...] = ()

        def __init__(self, *, task_id: str = "", **kwargs: Any) -> None:
            self.task_id = task_id


class PyCaretRunSensor(BaseSensorOperator):
    """True when the run succeeded; raises when it failed or was cancelled."""

    template_fields = ("run_id",)

    def __init__(
        self, *, run_id: str, pycaret_conn_id: str = PyCaretHook.default_conn_name, **kwargs: Any
    ) -> None:
        super().__init__(**kwargs)
        self.run_id = run_id
        self.pycaret_conn_id = pycaret_conn_id
        self.hook: PyCaretHook | None = None

    def poke(self, context: Any) -> bool:
        if self.hook is None:
            self.hook = PyCaretHook(self.pycaret_conn_id)
        run = self.hook.get_conn().get_run(self.run_id)
        status = run.get("status")
        if status == "succeeded":
            return True
        if status in ("failed", "cancelled"):
            from airflow_provider_mymlflow.client import PyCaretRunFailed

            raise AirflowException(str(PyCaretRunFailed(run)))
        return False
