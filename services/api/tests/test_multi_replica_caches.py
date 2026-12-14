"""Per-process caches stay correct or bounded with several API replicas."""

from __future__ import annotations

from types import SimpleNamespace

from pycaret_server import config as config_mod
from pycaret_server.serving import DeploymentRegistry


def _settings(monkeypatch, **kw):
    base = {"shared_cache_ttl_seconds": 0, "serving_cache_max_models": 0}
    base.update(kw)
    monkeypatch.setattr(config_mod, "get_settings", lambda: SimpleNamespace(**base))


def test_registry_unbounded_by_default(monkeypatch):
    _settings(monkeypatch)
    reg = DeploymentRegistry()
    monkeypatch.setattr(reg, "_load", lambda path: object())
    for i in range(20):
        reg.get(f"s{i}", f"/p{i}")
    assert len(reg._loaded) == 20


def test_registry_lru_cap_evicts_least_recently_used(monkeypatch):
    _settings(monkeypatch, serving_cache_max_models=2)
    reg = DeploymentRegistry()
    loads: list[str] = []

    def load(path):
        loads.append(path)
        return object()

    monkeypatch.setattr(reg, "_load", load)
    reg.get("a", "/a")
    reg.get("b", "/b")
    reg.get("a", "/a")  # a is now the most recent
    reg.get("c", "/c")  # evicts b
    assert set(reg._loaded) == {"a", "c"}
    reg.get("b", "/b")  # reloaded from the store
    assert loads.count("/b") == 2


def test_registry_reloads_when_another_replica_repointed_the_deployment(monkeypatch):
    """The cache key includes the artifact path, so a promote done elsewhere is picked up."""
    _settings(monkeypatch)
    reg = DeploymentRegistry()
    made = {"/v1": object(), "/v2": object()}
    monkeypatch.setattr(reg, "_load", lambda path: made[path])
    assert reg.get("slug", "/v1") is made["/v1"]
    assert reg.get("slug", "/v2") is made["/v2"]


def test_doctor_cache_ttl_only_for_weak_stamps(monkeypatch):
    from pycaret_server.data_doctor import cache

    _settings(monkeypatch, shared_cache_ttl_seconds=60)
    remote = ("remote", None, "classification", 1)
    local = ((123456, 10), None, "classification", 1)
    cache.put("ds-1", remote, {"r": 1})
    cache.put("ds-1", local, {"l": 1})
    assert cache.get("ds-1", remote) == {"r": 1}
    cache._AT[("ds-1", remote)] -= 1000  # another replica refreshed meanwhile
    cache._AT[("ds-1", local)] -= 1000
    assert cache.get("ds-1", remote) is None  # recomputed
    assert cache.get("ds-1", local) == {"l": 1}  # file stamp detects changes itself
    cache.clear("ds-1")
    assert ("ds-1", remote) not in cache._AT


def test_doctor_cache_without_ttl_is_unchanged(monkeypatch):
    from pycaret_server.data_doctor import cache

    _settings(monkeypatch, shared_cache_ttl_seconds=0)
    key = ("remote", None, "regression", 1)
    cache.put("ds-2", key, {"x": 1})
    cache._AT[("ds-2", key)] -= 10_000
    assert cache.get("ds-2", key) == {"x": 1}
    cache.clear("ds-2")


def test_profile_cache_ttl(monkeypatch):
    from pycaret_server.api import data_sources as ds

    _settings(monkeypatch, shared_cache_ttl_seconds=60)
    head = ("remote", 10, None)
    ds._profile_store("ds-3", (*head, {"p": 1}))
    assert ds._profile_hit("ds-3", head) == {"p": 1}
    ds._PROFILE_AT["ds-3"] -= 1000
    assert ds._profile_hit("ds-3", head) is None
    # a stamped upload entry is never aged out
    up = ((5, 99), 10, None)
    ds._profile_store("ds-4", (*up, {"q": 1}))
    ds._PROFILE_AT["ds-4"] -= 1000
    assert ds._profile_hit("ds-4", up) == {"q": 1}
    ds.invalidate_profile_cache("ds-3")
    ds.invalidate_profile_cache("ds-4")
    assert "ds-3" not in ds._PROFILE_AT
