"""In-process study: ask / report / tell plus a threaded ``optimize`` loop.

The same logic the server runs against its database, over a plain list. Handy
in a notebook or a script, and what the engine tests drive.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from pycaret.core.hpo import study as _study
from pycaret.core.hpo.space import HpoSpecError
from pycaret.core.hpo.study import StudySpec, TrialRecord


class LocalStudy:
    def __init__(self, spec: StudySpec | dict[str, Any], *, default_metric: str | None = None) -> None:
        self.spec = spec if isinstance(spec, StudySpec) else _study.parse_spec(spec, default_metric=default_metric)
        self.trials: list[TrialRecord] = []
        self._lock = threading.RLock()
        self._started = time.monotonic()

    # ----------------------------------------------------------------- ask/tell

    def ask(self) -> TrialRecord | None:
        """Next trial to run, or ``None`` when the budget is spent or a grid is exhausted."""
        with self._lock:
            if len(self.trials) >= self.spec.max_trials:
                return None
            if self.spec.timeout_s is not None and time.monotonic() - self._started >= self.spec.timeout_s:
                return None
            number = len(self.trials)
            params = _study.suggest(self.spec, self.trials, number)
            if params is None:
                return None
            t = TrialRecord(number=number, params=params)
            self.trials.append(t)
            return t

    def _get(self, number: int) -> TrialRecord:
        try:
            return self.trials[number]
        except IndexError as exc:
            raise HpoSpecError("hpo_trial_not_found", "unknown trial", number=number) from exc

    def report(self, number: int, step: int, value: float) -> bool:
        """Record an intermediate value; ``True`` means the trial should stop."""
        with self._lock:
            t = self._get(number)
            if t.state != "running":
                return False
            t.intermediate[int(step)] = float(value)
            return _study.should_prune(self.spec, t, self.trials, max_resource=None)

    def tell(self, number: int, values: Any, metrics: dict[str, float] | None = None) -> TrialRecord:
        with self._lock:
            t = self._get(number)
            t.values = _study.finite_values(self.spec, values)
            t.metrics = dict(metrics or {})
            for o, v in zip(self.spec.objectives, t.values, strict=True):
                t.metrics.setdefault(o.metric, v)
            t.feasible = _study.check_feasible(self.spec, t.metrics)
            t.state = "complete"
            return t

    def tell_pruned(self, number: int) -> TrialRecord:
        with self._lock:
            t = self._get(number)
            t.state = "pruned"
            return t

    def tell_failed(self, number: int) -> TrialRecord:
        with self._lock:
            t = self._get(number)
            t.state = "fail"
            return t

    # ----------------------------------------------------------------- results

    def best(self) -> list[TrialRecord]:
        with self._lock:
            return _study.best_trials(self.spec, self.trials)

    def importance(self) -> dict[str, float]:
        with self._lock:
            return _study.importance(self.spec, self.trials)

    def history(self) -> list[dict[str, Any]]:
        with self._lock:
            return _study.history(self.spec, self.trials)

    # ---------------------------------------------------------------- optimize

    def optimize(self, objective: Callable[..., Any], *, n_jobs: int | None = None) -> list[TrialRecord]:
        """Run ``objective(params, report)`` for every trial of the budget.

        ``objective`` returns a number, a list of numbers or an object with
        ``values`` / ``metrics`` (``TabularObjective`` results); it may raise
        ``TrialPruned`` or call ``report(step, value)`` and stop when it returns True.
        """
        from pycaret.core.hpo.tabular import TrialPruned

        def worker() -> None:
            while True:
                t = self.ask()
                if t is None:
                    return
                num = t.number

                def report(step: int, value: float, _n: int = num) -> bool:
                    return self.report(_n, step, value)

                try:
                    out = objective(dict(t.params), report)
                except TrialPruned:
                    self.tell_pruned(num)
                    continue
                except Exception:  # noqa: BLE001 - one bad candidate never ends the study
                    self.tell_failed(num)
                    continue
                try:
                    if hasattr(out, "values"):
                        self.tell(num, list(out.values), getattr(out, "metrics", None))
                    else:
                        self.tell(num, out)
                except HpoSpecError:
                    self.tell_failed(num)

        workers = max(1, n_jobs or self.spec.parallelism)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for f in [pool.submit(worker) for _ in range(workers)]:
                f.result()
        return self.best()
