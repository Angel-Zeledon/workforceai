"""System metrics sampler: fake psutil, /proc text parsing and nvidia-smi via an injected runner."""

from __future__ import annotations

import time
from types import SimpleNamespace

import pytest

from mlflow_es.tracking import _system as sysm
from mlflow_es.tracking._system import (
    NVIDIA_SMI,
    SystemMetricsSampler,
    parse_meminfo,
    parse_net_dev,
    parse_nvidia_smi,
    parse_proc_stat,
)

MB = 1024 * 1024

STAT_1 = "cpu  100 0 100 800 0 0 0 0 0 0\ncpu0 50 0 50 400 0 0 0 0 0 0\nintr 1\n"
STAT_2 = "cpu  200 0 200 1600 0 0 0 0 0 0\n"
MEMINFO = "MemTotal:        8000000 kB\nMemFree:          100000 kB\nMemAvailable:    6000000 kB\nBuffers: 5 kB\n"
NET_DEV = (
    "Inter-|   Receive                                                |  Transmit\n"
    " face |bytes    packets errs drop fifo frame compressed multicast|bytes    packets errs drop\n"
    "    lo: 5000000 10 0 0 0 0 0 0 5000000 10 0 0 0 0 0 0\n"
    "  eth0: 2097152 10 0 0 0 0 0 0 1048576 5 0 0 0 0 0 0\n"
    "  eth1: 1048576 10 0 0 0 0 0 0 1048576 5 0 0 0 0 0 0\n"
)


def fake_psutil(cpu: float = 12.5):
    return SimpleNamespace(
        cpu_percent=lambda interval=None: cpu,
        virtual_memory=lambda: SimpleNamespace(used=2 * MB, percent=33.0),
        disk_usage=lambda path: SimpleNamespace(percent=44.0),
        net_io_counters=lambda: SimpleNamespace(bytes_sent=3 * MB, bytes_recv=5 * MB),
    )


def no_gpu(cmd, timeout):
    raise FileNotFoundError("nvidia-smi")


# ----------------------------------------------------------------- parsers


def test_parse_proc_stat():
    assert parse_proc_stat(STAT_1) == (1000.0, 800.0)
    assert parse_proc_stat("garbage") is None


def test_parse_meminfo():
    used_mb, pct = parse_meminfo(MEMINFO)
    assert used_mb == pytest.approx(2_000_000 / 1024) and pct == pytest.approx(25.0)
    assert parse_meminfo("nothing") is None
    # No MemAvailable (old kernels): falls back to MemFree.
    assert parse_meminfo("MemTotal: 1000 kB\nMemFree: 250 kB\n")[1] == pytest.approx(75.0)


def test_parse_net_dev_skips_loopback_and_sums_interfaces():
    sent, recv = parse_net_dev(NET_DEV)
    assert sent == pytest.approx(2.0) and recv == pytest.approx(3.0)
    assert parse_net_dev("Inter-| x\n face | y\n") is None


def test_parse_nvidia_smi():
    assert parse_nvidia_smi("37, 1024\n 50 , 2048\n") == [(37.0, 1024.0), (50.0, 2048.0)]
    with pytest.raises(ValueError):
        parse_nvidia_smi("N/A, [Not Supported]")


# ----------------------------------------------------------------- psutil


def test_psutil_reading_has_every_cpu_key():
    s = SystemMetricsSampler(lambda m, step: None, psutil=fake_psutil(), runner=no_gpu)
    assert s.collect() == {
        "system/cpu_percent": 12.5,
        "system/memory_used_mb": 2.0,
        "system/memory_percent": 33.0,
        "system/disk_used_percent": 44.0,
        "system/net_sent_mb": 3.0,
        "system/net_recv_mb": 5.0,
    }


def test_psutil_cpu_counter_is_primed_on_construction():
    calls = []
    ps = fake_psutil()
    ps.cpu_percent = lambda interval=None: calls.append(interval) or 1.0
    SystemMetricsSampler(lambda m, step: None, psutil=ps, runner=no_gpu)
    assert calls == [None]


def test_gpu_keys_per_device_and_runner_contract():
    seen = []

    def runner(cmd, timeout):
        seen.append((cmd, timeout))
        return "37, 1024\n50, 2048\n"

    s = SystemMetricsSampler(lambda m, step: None, psutil=fake_psutil(), runner=runner)
    m = s.collect()
    assert seen == [(NVIDIA_SMI, 2.0)]
    assert NVIDIA_SMI[0] == "nvidia-smi" and "--query-gpu=utilization.gpu,memory.used" in NVIDIA_SMI
    assert "--format=csv,noheader,nounits" in NVIDIA_SMI
    assert m["system/gpu_0_utilization_percent"] == 37.0 and m["system/gpu_0_memory_used_mb"] == 1024.0
    assert m["system/gpu_1_utilization_percent"] == 50.0 and m["system/gpu_1_memory_used_mb"] == 2048.0


@pytest.mark.parametrize(
    "runner",
    [
        no_gpu,
        lambda cmd, timeout: "N/A, N/A",  # unparsable
        lambda cmd, timeout: "",  # no devices
    ],
)
def test_gpu_sampling_is_disabled_after_first_failure(runner):
    calls = []

    def counting(cmd, timeout):
        calls.append(1)
        return runner(cmd, timeout)

    s = SystemMetricsSampler(lambda m, step: None, psutil=fake_psutil(), runner=counting)
    for _ in range(3):
        assert not any("gpu" in k for k in s.collect())
    assert len(calls) == 1


def test_subprocess_timeout_disables_gpu():
    import subprocess

    def slow(cmd, timeout):
        raise subprocess.TimeoutExpired(cmd, timeout)

    s = SystemMetricsSampler(lambda m, step: None, psutil=fake_psutil(), runner=slow)
    assert "system/cpu_percent" in s.collect() and s._gpu_ok is False


# ------------------------------------------------------------------- /proc


def proc_reader(stats):
    files = {"/proc/meminfo": MEMINFO, "/proc/net/dev": NET_DEV}
    stat_iter = iter(stats)

    def read(path):
        if path == "/proc/stat":
            return next(stat_iter)
        return files.get(path)

    return read


def test_proc_fallback_computes_cpu_from_deltas():
    s = SystemMetricsSampler(
        lambda m, step: None,
        psutil=None,
        runner=no_gpu,
        read_file=proc_reader([STAT_1, STAT_2]),  # first read primes, second is the sample
    )
    m = s.collect()
    assert m["system/cpu_percent"] == pytest.approx(20.0)
    assert m["system/memory_used_mb"] == pytest.approx(2_000_000 / 1024)
    assert m["system/memory_percent"] == pytest.approx(25.0)
    assert m["system/net_sent_mb"] == pytest.approx(2.0) and m["system/net_recv_mb"] == pytest.approx(3.0)
    assert 0.0 <= m["system/disk_used_percent"] <= 100.0


def test_proc_fallback_skips_what_the_platform_lacks():
    s = SystemMetricsSampler(lambda m, step: None, psutil=None, runner=no_gpu, read_file=lambda p: None)
    m = s.collect()
    assert set(m) <= {"system/disk_used_percent"}


# ----------------------------------------------------------------- sampling


def test_sample_uses_running_step_index_and_skips_empty():
    logged = []
    s = SystemMetricsSampler(lambda m, step: logged.append((step, m)), psutil=fake_psutil(), runner=no_gpu)
    s.sample()
    s.sample()
    assert [step for step, _ in logged] == [0, 1]
    empty = SystemMetricsSampler(
        lambda m, step: logged.append("x"), psutil=None, runner=no_gpu, read_file=lambda p: None
    )
    empty._disk_path = "/definitely/not/a/path"
    assert empty.sample() == {} and "x" not in logged


def test_thread_samples_on_interval_and_stops():
    logged = []
    s = SystemMetricsSampler(
        lambda m, step: logged.append(step), interval=0.05, psutil=fake_psutil(), runner=no_gpu
    ).start()
    deadline = time.time() + 3
    while len(logged) < 3 and time.time() < deadline:
        time.sleep(0.01)
    s.stop()
    count = len(logged)
    assert count >= 3 and logged[:3] == [0, 1, 2]
    time.sleep(0.2)
    assert len(logged) == count


def test_thread_survives_a_failing_log_callback():
    attempts = []

    def log(m, step):
        attempts.append(step)
        raise RuntimeError("nope")

    s = SystemMetricsSampler(log, interval=0.05, psutil=fake_psutil(), runner=no_gpu).start()
    deadline = time.time() + 3
    while len(attempts) < 2 and time.time() < deadline:
        time.sleep(0.01)
    s.stop()
    assert len(attempts) >= 2


def test_default_runner_is_bounded_subprocess(monkeypatch):
    captured = {}

    def fake_run(cmd, **kw):
        captured.update(cmd=cmd, **kw)
        return SimpleNamespace(stdout="1, 2\n")

    monkeypatch.setattr(sysm.subprocess, "run", fake_run)
    assert sysm._run(NVIDIA_SMI, 2.0) == "1, 2\n"
    assert captured["timeout"] == 2.0 and captured["check"] is True and "shell" not in captured
