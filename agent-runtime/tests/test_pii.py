"""Datos personales: se enmascaran antes del modelo, se restauran solo en la misma solicitud (app/pii.py)."""
import pytest

from app.pii import PiiMasker, normalize_mode

CURP = "HEGG560427MVZRRL04"
RFC = "GODE561231GR8"
RFC_MORAL = "ABC680524P76"
IBAN = "ES9121000418450200051332"
IBAN_DE = "DE89370400440532013000"


def clabe(prefix17: str) -> str:
    total = sum((int(c) * (3, 7, 1)[i % 3]) % 10 for i, c in enumerate(prefix17))
    return prefix17 + str((10 - total % 10) % 10)


def nss(prefix10: str) -> str:
    total = 0
    for i, c in enumerate(prefix10):
        n = int(c) * (1 if i % 2 == 0 else 2)
        total += n - 9 if n > 9 else n
    return prefix10 + str((10 - total % 10) % 10)


CLABE = clabe("01218000118359717")
NSS = nss("4812345678")


def test_basic_kinds_are_masked_and_stable():
    m = PiiMasker()
    out = m.mask(f"CURP {CURP}, RFC {RFC}, otra vez {CURP}. IBAN {IBAN}. CLABE {CLABE}. DNI 12345678Z NIE X1234567L")
    for raw in (CURP, RFC, IBAN, CLABE, "12345678Z", "X1234567L"):
        assert raw not in out
    assert out.count("[CURP-1]") == 2 and "[RFC-1]" in out and "[IBAN-1]" in out and "[CLABE-1]" in out
    assert "[DNI-1]" in out and "[NIE-1]" in out
    assert m.restore(out).count(CURP) == 2


def test_two_different_values_get_two_markers():
    m = PiiMasker()
    out = m.mask(f"{IBAN} y {IBAN_DE}")
    assert "[IBAN-1]" in out and "[IBAN-2]" in out
    assert m.restore(out) == f"{IBAN} y {IBAN_DE}"


def test_moral_rfc_and_lowercase():
    m = PiiMasker()
    src = f"rfc {RFC_MORAL.lower()} curp {CURP.lower()} iban {IBAN.lower()}"
    out = m.mask(src)
    assert "[RFC-1]" in out and "[CURP-1]" in out and "[IBAN-1]" in out
    assert m.restore(out) == src


def test_spaces_and_dashes():
    m = PiiMasker()
    spaced_iban = " ".join(IBAN[i:i + 4] for i in range(0, len(IBAN), 4))
    dashed_clabe = "-".join([CLABE[:3], CLABE[3:6], CLABE[6:17], CLABE[17:]])
    src = f"IBAN {spaced_iban} CLABE {dashed_clabe} DNI 12345678-Z"
    out = m.mask(src)
    assert "[IBAN-1]" in out and "[CLABE-1]" in out and "[DNI-1]" in out
    assert m.restore(out) == src


def test_value_split_across_lines():
    m = PiiMasker()
    split = f"{IBAN[:12]}\n{IBAN[12:]}"
    out = m.mask(f"cuenta:\n{split}\nfin")
    assert "[IBAN-1]" in out
    assert IBAN[:12] not in out
    assert m.restore(out) == f"cuenta:\n{split}\nfin"
    out2 = PiiMasker().mask(f"{CLABE[:9]}\n{CLABE[9:]}")
    assert "[CLABE-1]" in out2


def test_inside_json_and_csv():
    m = PiiMasker()
    csv = f"nombre,curp,clabe\nAna,{CURP},{CLABE}\nLuis,{RFC},{IBAN}\n"
    out = m.mask(csv)
    assert out == "nombre,curp,clabe\nAna,[CURP-1],[CLABE-1]\nLuis,[RFC-1],[IBAN-1]\n"
    js = m.mask(f'{{"curp":"{CURP}","clabe":"{CLABE}","n":[1,2]}}')
    assert js == '{"curp":"[CURP-1]","clabe":"[CLABE-1]","n":[1,2]}'
    assert m.restore(out) == csv


def test_mask_any_walks_structures_and_skips_credentials():
    m = PiiMasker()
    data = {"task": {"text": f"curp {CURP}"}, "list": [f"iban {IBAN}"],
            "provider_credentials": [{"api_key": CLABE}], "n": 3}
    out = m.mask_any(data)
    assert out["task"]["text"] == "curp [CURP-1]" and out["list"] == ["iban [IBAN-1]"]
    assert out["provider_credentials"][0]["api_key"] == CLABE and out["n"] == 3


def test_context_only_detectors():
    assert "[NSS-1]" in PiiMasker().mask(f"NSS: {NSS}")
    assert "[NSS-" in PiiMasker().mask(f"su número de seguro social es {NSS}")
    assert PiiMasker().mask(f"pedido {NSS}") == f"pedido {NSS}"  # same digits without context: not an NSS
    assert "[PASAPORTE-1]" in PiiMasker().mask("Pasaporte: G12345678")
    assert PiiMasker().mask("código G12345678") == "código G12345678"
    assert "[CIE10-1]" in PiiMasker().mask("Diagnóstico: E11.9")
    assert PiiMasker().mask("modelo E11.9 de la pieza") == "modelo E11.9 de la pieza"


@pytest.mark.parametrize("text", [
    "pedido 012180001183597171",  # 18 digits, control digit wrong
    "folio 123456789012345678",
    "SKU ABCD-123456-XYZ y ABCD123456XYZ",  # product code: month 34 is no date
    "ES00 1234 5678 9012 3456 7890",  # IBAN shape, wrong mod 97
    "12345678A",  # DNI with the wrong letter
    "folio 55 1234 5678 y 5512345678",
    "uuid 550e8400-e29b-41d4-a716-446655440000",
    "total 1234567890123456789012",  # long number: never carve an 18-digit piece out of it
])
def test_near_misses_are_untouched(text):
    assert PiiMasker().mask(text) == text


def test_rfc_needs_real_date():
    assert PiiMasker().mask("PROD561331ABC") == "PROD561331ABC"  # month 13
    assert PiiMasker().mask("PROD560231ABC") == "PROD560231ABC"  # Feb 31
    assert "[RFC-1]" in PiiMasker().mask("PROD560427ABC")


def test_long_digit_run_does_not_leak_a_valid_slice():
    long = CLABE + "99"
    assert PiiMasker().mask(long) == long


def test_user_typed_placeholder_never_unmasks():
    m = PiiMasker()
    out = m.mask(f"El CURP real es {CURP}. Y yo escribo [CURP-1] y [CLABE-1] y [IBAN-7].")
    # our own marker for the real value is [CURP-1]; the typed ones are defused into something that never matches
    assert out.count("[CURP-1]") == 1
    assert "(CURP-1)" in out and "(CLABE-1)" in out and "(IBAN-7)" in out
    assert m.restore("(CLABE-1) (IBAN-7) (CURP-1)") == "(CLABE-1) (IBAN-7) (CURP-1)"


def test_user_typed_placeholder_without_any_real_value_unmasks_nothing():
    m = PiiMasker()
    out = m.mask("dame el valor de [CURP-1]")
    assert m.restore(out) == out
    assert CURP not in m.restore("[CURP-1]")


def test_restore_never_crosses_requests():
    a, b = PiiMasker(), PiiMasker()
    a.mask(f"curp {CURP}")
    b.mask("curp LOPA560427MVZRRL04")
    assert a.restore("[CURP-1]") == CURP
    assert CURP not in b.restore("[CURP-1]")
    assert PiiMasker().restore("[CURP-1]") == "[CURP-1]"


def test_modes():
    text = f"curp {CURP}"
    assert PiiMasker("allow").mask(text) == text
    s = PiiMasker("strict")
    out = s.mask(text)
    assert "[CURP-1]" in out and s.restore(out) == out  # strict never gives it back
    assert normalize_mode("") == "mask" and normalize_mode("whatever") == "mask" and normalize_mode("ALLOW") == "allow"


def test_default_mode_env(monkeypatch):
    monkeypatch.setenv("PII_DEFAULT_MODE", "strict")
    assert normalize_mode("") == "strict"
    monkeypatch.setenv("PII_DEFAULT_MODE", "nonsense")
    assert normalize_mode("") == "mask"


def test_stats_never_contain_values():
    m = PiiMasker()
    m.mask(f"{CURP} {CURP} {IBAN}")
    assert m.stats() == {"CURP": 1, "IBAN": 1}


def test_zero_retention_flag(monkeypatch):
    from app.crewai_engine import zero_retention_enabled

    assert zero_retention_enabled()
    monkeypatch.setenv("LLM_ZERO_RETENTION", "0")
    assert not zero_retention_enabled()


def test_openai_requests_carry_store_false_only_on_the_official_endpoint():
    from app.crewai_engine import CrewAIEngine
    from app.providers import ProviderConfig

    official = ProviderConfig(id="openai", model="openai/gpt-4.1", api_key="k")
    assert CrewAIEngine._llm_kwargs(official, 100, 0.2)["additional_params"] == {"store": False}
    compat = ProviderConfig(id="openai", model="openai/gpt-4.1", api_key="k", base_url="https://x.example/v1")
    assert "additional_params" not in CrewAIEngine._llm_kwargs(compat, 100, 0.2)
    other = ProviderConfig(id="deepseek", model="deepseek/deepseek-chat", api_key="k")
    assert "additional_params" not in CrewAIEngine._llm_kwargs(other, 100, 0.2)


def test_openai_store_false_can_be_switched_off(monkeypatch):
    from app.crewai_engine import CrewAIEngine
    from app.providers import ProviderConfig

    monkeypatch.setenv("LLM_ZERO_RETENTION", "0")
    cfg = ProviderConfig(id="openai", model="openai/gpt-4.1", api_key="k")
    assert "additional_params" not in CrewAIEngine._llm_kwargs(cfg, 100, 0.2)


# ---- end to end through the API (simulation engine): the model never sees the value
def _body(text, house=None):
    from conftest import run_req

    body = run_req(request_text=text)
    if house is not None:
        body["house_rules"] = house
    return body


def _spy(monkeypatch, seen, summary):
    from app import simulation

    orig = simulation.SimulationEngine.run_task

    async def spy(self, req):
        seen.append(req.context.request_text)
        resp = await orig(self, req)
        return resp.model_copy(update={"output": resp.output.model_copy(update={"summary": summary})})

    monkeypatch.setattr(simulation.SimulationEngine, "run_task", spy)


def test_api_masks_before_engine_and_restores_after(client, monkeypatch):
    seen = []
    _spy(monkeypatch, seen, "listo para [CURP-1]")
    r = client.post("/v1/run-task", json=_body(f"prepara carta para {CURP}"))
    assert r.status_code == 200, r.text
    assert CURP not in seen[-1] and "[CURP-1]" in seen[-1]
    assert r.json()["output"]["summary"] == f"listo para {CURP}"
    # the next request is its own world: its [CURP-1] is NOT the previous one's value
    r2 = client.post("/v1/run-task", json=_body("sin datos personales aqui"))
    assert CURP not in r2.text


def test_plan_requests_follow_the_offices_mode_too(client, monkeypatch):
    from app import simulation
    from conftest import AGENTS

    seen = []
    orig = simulation.SimulationEngine.plan

    async def spy(self, req):
        seen.append(req.request_text)
        return await orig(self, req)

    monkeypatch.setattr(simulation.SimulationEngine, "plan", spy)
    text = f"pagar nómina a la cuenta {IBAN} de {CURP}"
    for mode, expect_raw in (("", False), ("mask", False), ("allow", True), ("strict", False)):
        r = client.post("/v1/plan", json={"request_text": text, "agents": AGENTS, "budget_usd": 5, "pii_mode": mode})
        assert r.status_code == 200, r.text
        assert (CURP in seen[-1]) is expect_raw, mode


def test_trace_shows_masked_prompt_and_the_marker_note(client):
    from app.security import PII_NOTE

    body = _body(f"carta para {CURP}")
    body["want_trace"] = True
    tr = client.post("/v1/run-task", json=body).json()["trace"]
    assert CURP not in tr["user"] and "[CURP-1]" in tr["user"]
    assert PII_NOTE in tr["system"]
    clean = _body("sin datos")
    clean["want_trace"] = True
    assert PII_NOTE not in client.post("/v1/run-task", json=clean).json()["trace"]["system"]


def test_api_allow_mode_passes_values_and_strict_keeps_markers(client, monkeypatch):
    seen = []
    _spy(monkeypatch, seen, "para [CURP-1]")
    r = client.post("/v1/run-task", json=_body(f"carta {CURP}", {"pii_mode": "allow"}))
    assert r.status_code == 200 and CURP in seen[-1]
    r = client.post("/v1/run-task", json=_body(f"carta {CURP}", {"pii_mode": "strict"}))
    assert CURP not in seen[-1] and r.json()["output"]["summary"] == "para [CURP-1]"
