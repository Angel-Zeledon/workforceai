"""Catalogue and registration of the AWS / Azure / Google connectors (no network, no client libraries)."""

from __future__ import annotations

from pycaret_server.connectors import catalog_cloud, drivers_cloud
from pycaret_server.connectors.spec import GROUPS


def test_every_spec_has_a_driver_of_the_same_kind() -> None:
    drivers = drivers_cloud.build()
    kinds = {s.kind for s in catalog_cloud.SPECS}
    assert kinds == set(drivers)
    for kind, driver in drivers.items():
        assert driver.kind == kind


def test_groups_and_capabilities_are_consistent() -> None:
    for s in catalog_cloud.SPECS:
        assert s.group in {"aws", "azure", "google"}
        assert set(s.also_in) <= set(GROUPS)
        keys = [f.key for f in s.fields]
        assert len(keys) == len(set(keys)), s.kind
        if s.sql:
            assert s.dialect, s.kind
        assert ("incremental" in s.capabilities) == (s.kind not in {
            "bigtable", "google_sheets", "adls_gen2"
        }), s.kind


def test_nosql_services_are_listed_under_nosql_too() -> None:
    by = {s.kind: s for s in catalog_cloud.SPECS}
    for kind in ("dynamodb", "firestore", "cosmos_db", "bigtable"):
        assert "nosql" in by[kind].also_in
    assert by["spanner"].also_in == ()


def test_every_package_is_permissive() -> None:
    ok = ("MIT", "Apache-2.0", "BSD", "ISC", "PSF", "LGPL-3.0 (pre-existing")
    for s in catalog_cloud.SPECS:
        if s.package:
            assert s.license.startswith(ok), (s.kind, s.license)


def test_adls_is_an_object_store_kind() -> None:
    from pycaret_server.datasources.factory import OBJECT_KINDS

    assert "adls_gen2" in OBJECT_KINDS
