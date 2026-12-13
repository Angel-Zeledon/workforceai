"""Salarios, correos y telefonos antes del modelo, y las reglas de proteccion de datos del departamento."""
import pytest

from app.main import pii_begin
from app.models import ChatReplyRequest
from app.pii import PiiMasker, PolicyBlocked


@pytest.mark.parametrize("text,secret", [
    ("El salario de Ana es de $45,000 mensuales", "45,000"),
    ("Su sueldo bruto mensual: 38.500,00 MXN", "38.500,00"),
    ("Nómina de marzo: $1,250,000.00 pesos", "1,250,000.00"),
    ("Employee salary is $120,000 per year", "120,000"),
    ("The payroll total for Jane: USD 8,500", "8,500"),
    ("Her bonus: €12.000", "12.000"),
    ("Compensation of 95k for the VP", "95k"),
    ("O salário dele é de R$ 7.200,00", "7.200,00"),
    ("folha de pagamento: R$ 150.000", "150.000"),
    ("Le subimos el sueldo a 18000 este mes", None),  # no connector: documented gap, must not crash
    ("salario de 18000", "18000"),
    ("$45,000 de salario para el gerente", "45,000"),
    ("25,000 MXN mensuales de sueldo", "25,000"),
    ("aguinaldo de 30 mil pesos", "30 mil"),
])
def test_salaries_are_masked(text, secret):
    m = PiiMasker()
    out = m.mask(text)
    if secret is None:
        return
    assert secret not in out, out
    assert "[SALARIO-1]" in out
    assert m.restore(out) == text


@pytest.mark.parametrize("text", [
    "Factura A-2024-0381 por un total de $12,500.00 con vencimiento 15/03/2025",
    "Invoice total $1,200.50; payroll runs on Friday",
    "Pedido 884412 enviado el 2025-03-15 por 3 piezas, importe $4,999.00",
    "El total de la orden es 45,000 pesos y la nómina se paga el 15",
    "La nómina de 2025 se revisa en enero",
    "Salario mínimo: revisar la ley; monto de la factura $9,800",
    "Costo del proyecto $250,000 aprobado por finanzas",
    "Payroll 2024 and invoice 1,234 are separate",
    "Reunión de nómina el 12-03-2025 a las 10:00",
    "Presupuesto anual de marketing: $1,200,000 MXN",
    "salary review on 03/15/2025",
    "factura 55-1234-5678 y orden 5512345678",
    "El bono de bienvenida es una tarjeta de regalo",
])
def test_no_false_positive_salary_phone(text):
    m = PiiMasker()
    assert m.mask(text) == text


@pytest.mark.parametrize("text,raw", [
    ("Escríbele a ana.lopez+rh@corp-mx.com.mx hoy", "ana.lopez+rh@corp-mx.com.mx"),
    ("Contact: John.Doe@Example.co.uk, thanks", "John.Doe@Example.co.uk"),
    ("Llámame al +52 55 1234 5678 mañana", "+52 55 1234 5678"),
    ("Mi celular: 55 1234 5678", "55 1234 5678"),
    ("Tel. (55) 1234-5678", "(55) 1234-5678"),
    ("WhatsApp +34 612 345 678", "+34 612 345 678"),
    ("telefone: (11) 98765-4321", "(11) 98765-4321"),
    ("+55 11 98765-4321", "+55 11 98765-4321"),
    ("Tel 612345678", "612345678"),
    ("phone: +1 (415) 555-0132", "+1 (415) 555-0132"),
])
def test_email_and_phones_masked(text, raw):
    m = PiiMasker()
    out = m.mask(text)
    assert raw not in out, out
    assert m.restore(out) == text


@pytest.mark.parametrize("text", [
    "Ref 2024-03-15 10:45:00 entrega",
    "Total 1234567890 unidades",
    "Orden #5512345678",
    "Folio 912 345 678 de la factura",
    "Versión 3.10.2 publicada, build 20250315",
    "Importe 1.234.567,89 EUR",
    "RFC y CURP sin datos; arroba @equipo y correo sin dominio ana@",
    "Pedido 612345678 listo",
])
def test_phone_email_false_positives(text):
    m = PiiMasker()
    assert m.mask(text) == text


def test_modes():
    text = "Salario de Ana: $45,000. Correo ana@corp.com"
    m = PiiMasker("mask")
    out = m.mask(text)
    assert "45,000" not in out and "ana@corp.com" not in out and m.restore(out) == text
    s = PiiMasker("strict")
    out = s.mask(text)
    assert s.restore(out) == out and "[SALARIO-1]" in out and "[EMAIL-1]" in out
    a = PiiMasker("allow")
    assert a.mask(text) == text


def test_same_value_same_marker_and_checksum_ones_kept():
    m = PiiMasker()
    out = m.mask("salario $45,000; otra vez salario de $45,000 y IBAN ES9121000418450200051332")
    assert out.count("[SALARIO-1]") == 2 and "[IBAN-1]" in out


def test_requests_do_not_share_state():
    a, b = PiiMasker(), PiiMasker()
    a.mask("correo a@corp.com")
    assert b.restore("[EMAIL-1]") == "[EMAIL-1]"


# ------------------------------------------------------------- department rules
RULES = {"detectors": {"email": "mask"}, "keywords": ["Proyecto Fénix", "adquisición"], "keyword_action": "mask"}


def test_keywords_masked_accent_and_case_insensitive_with_word_edges():
    m = PiiMasker("allow", RULES)
    assert m.active
    out = m.mask("El PROYECTO FENIX y la Adquisicion; no readquisiciones. Mail a x@y.com")
    assert "FENIX" not in out and "Adquisicion" not in out and "x@y.com" not in out
    assert "readquisiciones" in out  # inside another word: untouched
    assert m.restore(out).startswith("El PROYECTO FENIX y la Adquisicion")


def test_block_rule_refuses():
    m = PiiMasker("mask", {"keywords": ["confidencial-x"], "keyword_action": "block"})
    with pytest.raises(PolicyBlocked) as e:
        m.mask("esto es CONFIDENCIAL-X")
    assert "palabra reservada" in e.value.kinds
    m2 = PiiMasker("mask", {"detectors": {"card": "block"}})
    with pytest.raises(PolicyBlocked):
        m2.mask("tarjeta 4111 1111 1111 1111")
    assert m2.mask("pedido 4111 1111 1111 1112") == "pedido 4111 1111 1111 1112"  # fails Luhn


def test_malformed_rules_are_ignored():
    for raw in ("x", 5, {"detectors": "no"}, {"keywords": "no"}, {"detectors": {"nope": "mask"}}, {"keywords": ["ab"]}):
        m = PiiMasker("allow", raw)
        assert not m.active
        assert m.mask("ana@corp.com") == "ana@corp.com"


def test_rules_travel_in_request_and_are_not_masked_themselves():
    req = ChatReplyRequest.model_validate({
        "agent": {"id": "a"}, "text": "Revisa el proyecto fenix, correo ana@corp.com", "pii_mode": "allow",
        "dlp_rules": {"keywords": ["proyecto fenix"], "detectors": {"email": "mask"}}})
    req2, pm = pii_begin(req)
    assert "ana@corp.com" not in req2.text and "fenix" not in req2.text.lower()
    assert req2.dlp_rules == req.dlp_rules  # the rule's own words are never rewritten
    assert pm.restore(req2.text) == req.text


def test_block_rule_in_request_is_a_plain_422():
    from fastapi import HTTPException
    req = ChatReplyRequest.model_validate({
        "agent": {"id": "a"}, "text": "usa la palabra secretisima",
        "dlp_rules": {"keywords": ["secretisima"], "keyword_action": "block"}})
    with pytest.raises(HTTPException) as e:
        pii_begin(req)
    assert e.value.status_code == 422 and e.value.detail["code"] == "data_policy_blocked"


