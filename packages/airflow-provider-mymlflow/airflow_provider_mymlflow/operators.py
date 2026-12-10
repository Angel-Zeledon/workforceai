"""``PyCaretRunPipelineOperator``: start a pipeline run and (by default) wait for it."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from airflow_provider_mymlflow.client import PyCaretRunFailed
from airflow_provider_mymlflow.hooks import PyCaretHook

try:
    from airflow.exceptions import AirflowException
    from airflow.models import BaseOperator
except ImportError:  # pragma: no cover - exercised when Airflow is absent
    AirflowException = RuntimeError  # type: ignore[assignment,misc]

    class BaseOperator:  # type: ignore[no-redef]
        template_fields: tuple[str, ...] = ()

        def __init__(self, *, task_id: str = "", **kwargs: Any) -> None:
            self.task_id = task_id


class PyCaretRunPipelineOperator(BaseOperator):
    """Trigger a pipeline of the control plane; the return value (the run id) goes to XCom.

    Give ``pipeline_id`` or ``workspace_id`` + ``pipeline_name``. With ``wait_for_completion``
    (default) the task polls every ``poll_interval`` seconds until the run succeeds; it fails
    with the failing step key when the run fails or is cancelled, and cancels the run when the
    task is killed. A run that waits for an approval keeps the task running (up to ``timeout``).
    """

    template_fields = ("pipeline_id", "workspace_id", "pipeline_name", "pipeline_params", "version")

    def __init__(
        self,
        *,
        pipeline_id: str | None = None,
        workspace_id: str | None = None,
        pipeline_name: str | None = None,
        pipeline_params: Mapping[str, Any] | None = None,
        version: int | None = None,
        pycaret_conn_id: str = PyCaretHook.default_conn_name,
        wait_for_completion: bool = True,
        poll_interval: float = 10.0,
        timeout: float | None = 3600.0,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        if not pipeline_id and not (workspace_id and pipeline_name):
            raise ValueError("give pipeline_id, or workspace_id and pipeline_name")
        self.pipeline_id = pipeline_id
        self.workspace_id = workspace_id
        self.pipeline_name = pipeline_name
        self.pipeline_params = dict(pipeline_params or {})
        self.version = version
        self.pycaret_conn_id = pycaret_conn_id
        self.wait_for_completion = wait_for_completion
        self.poll_interval = poll_interval
        self.timeout = timeout
        self.hook: PyCaretHook | None = None
        self.run_id: str | None = None

    def _hook(self) -> PyCaretHook:
        if self.hook is None:
            self.hook = PyCaretHook(self.pycaret_conn_id)
        return self.hook

    def execute(self, context: Any) -> str:
        api = self._hook().get_conn()
        pid = self.pipeline_id or api.find_pipeline(self.workspace_id, self.pipeline_name)
        run = api.trigger(pid, self.pipeline_params, version=self.version)
        self.run_id = run["id"]
        if self.wait_for_completion:
            try:
                api.wait(self.run_id, poll_interval=self.poll_interval, timeout=self.timeout)
            except PyCaretRunFailed as exc:
                raise AirflowException(str(exc)) from exc
        return self.run_id

    def on_kill(self) -> None:
        if self.run_id:
            try:
                self._hook().get_conn().cancel(self.run_id)
            except Exception:  # noqa: BLE001 - best effort while the task is being killed
                pass
