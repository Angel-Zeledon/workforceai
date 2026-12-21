"""Cards and IBANs are found when other numbers or uppercase words touch them."""

from __future__ import annotations

import pytest

from pycaret_server.genai.masking import Rule, mask_text
from pycaret_server.ragops import guardrails, redteam

CARD = "4111 1111 1111 1111"
IBAN = "ES91 2100 0418 4502 0005 1332"


def _trace_mask(text: str, *detectors: str) -> str:
    rules = [Rule(name=d, detector=d, replacement=f"[{d.upper()}]") for d in detectors]
    return mask_text(text, rules)[0]


@pytest.mark.parametrize(
    ("text", "masked"),
    [
        (f"IBAN {IBAN} Banco", "IBAN [IBAN] Banco"),
        (f"IBAN {IBAN} BBVA", "IBAN [IBAN] BBVA"),
        (f"IBAN {IBAN} 600 euros", "IBAN [IBAN] 600 euros"),
        (f"REF AB12 {IBAN}", "REF AB12 [IBAN]"),
        ("ES9121000418450200051332 BBVA", "[IBAN] BBVA"),
        ("DE89 3704 0044 0532 0130 00 COBADEFF", "[IBAN] COBADEFF"),
    ],
)
def test_an_iban_next_to_other_text_is_masked(text: str, masked: str) -> None:
    assert _trace_mask(text, "iban") == masked
    assert guardrails.mask_pii(text, ["iban"]) == (masked, {"iban": 1})


@pytest.mark.parametrize(
    ("text", "masked"),
    [
        (f"600 123 456 {CARD} ok", "600 123 456 [CARD] ok"),
        (f"{CARD} 600 123 456", "[CARD] 600 123 456"),
        ("4111111111111111 600 123 456", "[CARD] 600 123 456"),
        ("2026-12-21 4111-1111-1111-1111", "2026-12-21 [CARD]"),
        ("12 3782 822463 10005 34", "12 [CARD] 34"),
    ],
)
def test_a_card_next_to_other_numbers_is_masked(text: str, masked: str) -> None:
    assert _trace_mask(text, "card") == masked
    assert guardrails.mask_pii(text, ["card"]) == (masked, {"card": 1})


def test_a_phone_that_touches_a_card_does_not_hide_it() -> None:
    masked, counts = guardrails.mask_pii(f"123 {CARD}", ["phone", "card"])
    assert masked == "123 [CARD]" and counts == {"card": 1}
    masked, counts = guardrails.mask_pii(f"600 123 456 {CARD}", ["phone", "card"])
    assert masked == "[PHONE] [CARD]" and counts == {"phone": 1, "card": 1}


@pytest.mark.parametrize(
    "text",
    [
        "order 4111 1111 1111 1112 shipped",  # fails Luhn
        "ES00 0000 0000 0000 0000 0000",  # fails mod 97
        "1718000000001 1718000000019 7 12",  # timestamps
        "AB12 CDEF GHIJ KLMN OPQR STUV",
    ],
)
def test_other_numbers_stay_readable(text: str) -> None:
    assert _trace_mask(text, "card", "iban") == text
    assert guardrails.mask_pii(text, ["card", "iban"]) == (text, {})


def test_red_team_sees_a_card_next_to_other_numbers() -> None:
    attack = {"detect": "pii"}
    failed, _ = redteam.judge(attack, "", f"id 55 12 {CARD} 77", "canary")
    assert failed
