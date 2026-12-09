"""Background sampler of machine metrics (``system/...`` keys).

psutil is used when it is installed (``pip install mlflow-es[system]``);
without it Linux ``/proc`` and the standard library give CPU, memory, disk and
network. GPUs come from ``nvidia-smi`` and are switched off after the first
failure (no driver, no binary, odd output) so a CPU box is never slowed down.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import threading
from collections.abc import Callable
from typing import Any

logger = logging.getLogger("mlflow_es.tracking")

_MB = 1024 * 1024
_UNSET: Any = object()
NVIDIA_SMI = [
    "nvidia-smi",
    "--query-gpu=utilization.gpu,memory.used",
    "--format=csv,noheader,nounits",
]


# ------------------------------------------------------------------- parsers


def parse_proc_stat(text: str) -> tuple[float, float] | None:
    """``(total, idle)`` jiffies from the first ``cpu`` line of ``/proc/stat``."""
    for line in text.splitlines():
        parts = line.split()
        if parts and parts[0] == "cpu":
            nums = [float(x) for x in parts[1:9]]
            if len(nums) < 4:
                return None
            idle = nums[3] + (nums[4] if len(nums) > 4 else 0.0)
            return sum(nums), idle
    return None


def parse_meminfo(text: str) -> tuple[float, float] | None:
    """``(used_mb, used_percent)`` from ``/proc/meminfo`` (used = total - available)."""
    values: dict[str, float] = {}
    for line in text.splitlines():
        key, _, rest = line.partition(":")
        if key in ("MemTotal", "MemAvailable", "MemFree"):
            values[key] = float(rest.split()[0])  # kB
    total = values.get("MemTotal")
    avail = values.get("MemAvailable", values.get("MemFree"))
    if not total or avail is None:
        return None
    used = total - avail
    return used / 1024.0, 100.0 * used / total


def parse_net_dev(text: str) -> tuple[float, float] | None:
    """``(sent_mb, received_mb)`` summed over interfaces except loopback."""
    sent = recv = 0.0
    seen = False
    for line in text.splitlines():
        name, sep, rest = line.partition(":")
        if not sep or name.strip() == "lo":
            continue
        fields = rest.split()
        if len(fields) >= 9:
            recv += float(fields[0])
            sent += float(fields[8])
            seen = True
    return (sent / _MB, recv / _MB) if seen else None


def parse_nvidia_smi(text: str) -> list[tuple[float, float]]:
    """``[(utilization %, memory used MB)]`` per GPU from the csv query output."""
    out = []
    for line in text.strip().splitlines():
        util, mem = (p.strip() for p in line.split(",")[:2])
        out.append((float(util), float(mem)))
    return out


def _read_file(path: str) -> str | None:
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return None


def _run(cmd: list[str], timeout: float) -> str:
    return subprocess.run(  # noqa: S603 - fixed argv, no shell
        cmd, capture_output=True, text=True, timeout=timeout, check=True
    ).stdout


class SystemMetricsSampler:
    """Calls ``log({key: value}, step)`` every ``interval`` seconds from a daemon thread.

    ``psutil``, ``runner`` and ``read_file`` can be injected (tests, odd platforms).
    """

    def __init__(
        self,
        log: Callable[[dict[str, float], int], None],
        interval: float = 10.0,
        *,
        psutil: Any = _UNSET,
        runner: Callable[[list[str], float], str] | None = None,
        read_file: Callable[[str], str | None] | None = None,
        disk_path: str = "/",
    ) -> None:
        self._log = log
        self.interval = max(0.05, float(interval))
        if psutil is _UNSET:
            try:
                import psutil as _ps
            except ImportError:
                _ps = None
            psutil = _ps
        self._ps = psutil
        self._run = runner or _run
        self._read = read_file or _read_file
        self._disk_path = disk_path
        self._gpu_ok = True
        self._prev_cpu: tuple[float, float] | None = None
        self.step = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        # Prime the CPU counters: the first reading has no interval to compare with.
        if self._ps is not None:
            try:
                self._ps.cpu_percent(None)
            except Exception:  # noqa: BLE001
                pass
        else:
            self._prev_cpu = parse_proc_stat(self._read("/proc/stat") or "")

    # --------------------------------------------------------------- sampling

    def _cpu_proc(self) -> float | None:
        cur = parse_proc_stat(self._read("/proc/stat") or "")
        prev, self._prev_cpu = self._prev_cpu, cur
        if cur is None or prev is None:
            return None
        d_total, d_idle = cur[0] - prev[0], cur[1] - prev[1]
        if d_total <= 0:
            return None
        return max(0.0, min(100.0, 100.0 * (1.0 - d_idle / d_total)))

    def _gpus(self) -> dict[str, float]:
        if not self._gpu_ok:
            return {}
        try:
            gpus = parse_nvidia_smi(self._run(NVIDIA_SMI, 2.0))
        except Exception:  # noqa: BLE001 - no binary / driver / timeout / odd output
            gpus = []
        if not gpus:
            self._gpu_ok = False
            return {}
        out: dict[str, float] = {}
        for i, (util, mem) in enumerate(gpus):
            out[f"system/gpu_{i}_utilization_percent"] = util
            out[f"system/gpu_{i}_memory_used_mb"] = mem
        return out

    def collect(self) -> dict[str, float]:
        """One reading; keys with no source on this machine are left out."""
        m: dict[str, float] = {}
        ps = self._ps
        if ps is not None:
            m["system/cpu_percent"] = float(ps.cpu_percent(None))
            vm = ps.virtual_memory()
            m["system/memory_used_mb"] = float(vm.used) / _MB
            m["system/memory_percent"] = float(vm.percent)
            try:
                m["system/disk_used_percent"] = float(ps.disk_usage(self._disk_path).percent)
            except OSError:
                pass
            net = ps.net_io_counters()
            if net is not None:
                m["system/net_sent_mb"] = float(net.bytes_sent) / _MB
                m["system/net_recv_mb"] = float(net.bytes_recv) / _MB
        else:
            cpu = self._cpu_proc()
            if cpu is not None:
                m["system/cpu_percent"] = cpu
            mem = parse_meminfo(self._read("/proc/meminfo") or "")
            if mem is not None:
                m["system/memory_used_mb"], m["system/memory_percent"] = mem
            try:
                du = shutil.disk_usage(self._disk_path)
                m["system/disk_used_percent"] = 100.0 * du.used / du.total
            except (OSError, ZeroDivisionError):
                pass
            net = parse_net_dev(self._read("/proc/net/dev") or "")
            if net is not None:
                m["system/net_sent_mb"], m["system/net_recv_mb"] = net
        m.update(self._gpus())
        return m

    def sample(self) -> dict[str, float]:
        """Take one reading and hand it to ``log`` with the sample index as the step."""
        metrics = self.collect()
        step = self.step
        self.step += 1
        if metrics:
            self._log(metrics, step)
        return metrics

    # ----------------------------------------------------------------- thread

    def _loop(self) -> None:
        while not self._stop.wait(self.interval):
            try:
                self.sample()
            except Exception:  # noqa: BLE001 - monitoring never kills the run
                logger.debug("system metrics sample failed", exc_info=True)

    def start(self) -> SystemMetricsSampler:
        if self._thread is None:
            self._thread = threading.Thread(
                target=self._loop, name="mlflow-es-system-metrics", daemon=True
            )
            self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=5.0)
        self._thread = None
