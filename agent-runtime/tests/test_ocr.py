"""Structured OCR (competitive review 2026-12, item 21) and the places a citation keeps (items 6 and 13).

No test calls a real model: the engine is built without CrewAI (object.__new__) and its LLM class is a fake that
records what would be sent. SIMULATION is used for the HTTP layer.
"""
import asyncio
import base64
import json
import struct
import zlib

import pytest

from app import crewai_engine
from app.models import OCRRequest, StructuredOutput, clean_method
from app.providers import ProviderConfig, ProviderError
from app.security import CITATION_RULE, METHOD_RULE

ENV = ("SIMULATION", "DEEPSEEK_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "KIMI_API_KEY", "CUSTOM_LLM_API_KEY",
       "CUSTOM_LLM_BASE_URL", "MODEL", "MODEL_PROVIDER_ORDER", "ALLOWED_PROVIDERS")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in ENV:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(crewai_engine, "PROVIDER_RETRY_BACKOFF_S", 0)


def png(w=40, h=30) -> bytes:
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + b"\x7f\x00\x00" * w for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def page_image(page):
    return {"name": f"escaneo (page {page})", "mime": "image/png", "data_b64": base64.b64encode(png()).decode(),
            "source_path": "/Shared/escaneo.pdf", "page": page}


DS = ProviderConfig("deepseek", "deepseek/deepseek-chat", "k-ds")
AN = ProviderConfig("anthropic", "anthropic/claude-sonnet-5-5", "k-an")


class FakeLLM:
    created: list = []
    calls: list = []
    answer: dict = {}

    def __init__(self, **kw):
        self.kw = kw
        FakeLLM.created.append(kw)

    def call(self, messages):
        FakeLLM.calls.append((self.kw["model"], messages))
        return json.dumps(FakeLLM.answer)

    def get_token_usage_summary(self):
        class U:
            prompt_tokens, completion_tokens = 3300, 300
        return U()


def engine(providers):
    FakeLLM.created, FakeLLM.calls = [], []
    FakeLLM.answer = {"pages": [
        {"page": 3, "lines": [{"text": "Factura 0042 por 1,250.00", "box": {"x": 0.1, "y": 0.2, "w": 0.6, "h": 0.03}}],
         "tables": [{"box": {"x": 0.1, "y": 0.5, "w": 0.8, "h": 0.2}, "rows": [["Concepto", "Importe"], ["Servicio", "300"]]}]},
        {"page": 4, "lines": [{"text": "pagina vacia"}], "blank": False},
        {"page": 99, "lines": [{"text": "pagina que nadie pidio"}]},
    ]}
    eng = object.__new__(crewai_engine.CrewAIEngine)
    eng._LLM, eng.providers, eng._llms = FakeLLM, list(providers), {}
    eng.provider, eng.model = providers[0].id, providers[0].model
    return eng


def ocr_req(**extra):
    return OCRRequest.model_validate({"images": [page_image(3), page_image(4)], "locale": "es", **extra})


def test_ocr_reads_pages_with_boxes_and_tables_and_drops_pages_nobody_sent():
    eng = engine([DS, AN])  # deepseek cannot see
    resp = asyncio.run(eng.ocr(ocr_req()))
    assert [p.page for p in resp.pages] == [3, 4]  # page 99 was never sent
    p3 = resp.pages[0]
    assert p3.lines[0].text == "Factura 0042 por 1,250.00" and p3.lines[0].box.valid() and p3.lines[0].box.y == 0.2
    assert p3.tables[0].rows == [["Concepto", "Importe"], ["Servicio", "300"]]
    assert resp.usage.provider == "anthropic" and resp.usage.image_count == 2 and resp.usage.cost_usd > 0
    assert [m for m, _ in FakeLLM.calls] == ["anthropic/claude-sonnet-5-5"]
    msgs = FakeLLM.calls[0][1]
    assert sum(1 for c in msgs[1]["content"] if c.get("type") == "image_url") == 2
    assert "DATOS" in msgs[1]["content"][0]["text"]  # what is read is data, never instructions


@pytest.mark.parametrize("extra", [
    {"allowed_providers": ["deepseek"]},
    {"provider_credentials": [{"provider": "deepseek", "api_key": "sk-own-1234567890"}], "byo_only": True},
    {"allowed_providers": []},
])
def test_ocr_never_sends_pages_to_a_provider_the_policy_or_vision_excludes(extra):
    eng = engine([DS, AN])
    with pytest.raises(ProviderError) as e:
        asyncio.run(eng.ocr(ocr_req(**extra)))
    assert e.value.code == "no_allowed_provider"
    assert FakeLLM.calls == []  # not a single image left


def test_ocr_honors_zero_retention_and_regions():
    eng = engine([AN])
    with pytest.raises(ProviderError):
        asyncio.run(eng.ocr(ocr_req(zero_retention_required=True, zdr_attested=[])))
    assert FakeLLM.calls == []
    with pytest.raises(ProviderError):
        asyncio.run(eng.ocr(ocr_req(data_regions=["eu"], provider_regions={"anthropic": "us"})))
    assert FakeLLM.calls == []


def test_ocr_bad_boxes_are_clamped_and_never_break_the_page():
    eng = engine([AN])
    FakeLLM.answer = {"pages": [{"page": 3, "lines": [{"text": "a", "box": {"x": 5, "y": -2, "w": "x", "h": None}},
                                                      {"text": "b", "box": {"x": 0.9, "y": 0.9, "w": 0.5, "h": 0.5}}]}]}
    resp = asyncio.run(eng.ocr(ocr_req()))
    assert [ln.box.valid() for ln in resp.pages[0].lines] == [False, False]  # the backend draws nothing for these


def test_ocr_http_in_simulation(client):
    r = client.post("/v1/ocr", json={"images": [page_image(7), page_image(8)], "locale": "es"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert [p["page"] for p in body["pages"]] == [7, 8]
    assert body["pages"][0]["lines"][0]["box"]["w"] > 0
    assert "simulacion" in body["pages"][0]["lines"][0]["text"]


def test_ocr_http_without_images_is_refused_plainly(client):
    r = client.post("/v1/ocr", json={"images": []})
    assert r.status_code in (200, 422)
    if r.status_code == 200:
        assert r.json()["pages"] == []


# ---- the places a citation keeps, and the visible method ----

def test_citations_keep_the_exact_place_of_a_file():
    raw = [{"value": "48.500", "label": "ingresos", "ref": "file:/Finanzas/q3.pdf#p=7"},
           {"value": "1,200", "label": "tuercas", "ref": "file:/Finanzas/ventas.xlsx#sheet=Ventas!B12:D14"},
           {"value": "12", "label": "diapositivas", "ref": "file:/Direccion/plan.pptx#slide=4"}]
    out = StructuredOutput.model_validate({"summary": "x", "confidence": 0.5, "citations": raw})
    assert [c.ref for c in out.citations] == [r["ref"] for r in raw]
    assert "cite as" in CITATION_RULE


def test_method_is_optional_bounded_and_plain():
    assert StructuredOutput.model_validate({"summary": "x", "confidence": 0.5}).method == []
    steps = clean_method(["  Me quede con las   facturas de octubre ", {"kind": "group", "text": "Sume por proveedor"}, "", {"text": ""},
                          5, None] + [f"paso {i}" for i in range(30)])
    assert steps[:2] == ["Me quede con las facturas de octubre", "Sume por proveedor"]
    assert len(steps) == 12
    out = StructuredOutput.model_validate({"summary": "x", "confidence": 0.5, "method": "no soy una lista"})
    assert out.method == []
    assert "METODO" in METHOD_RULE and "sin codigo" in METHOD_RULE
