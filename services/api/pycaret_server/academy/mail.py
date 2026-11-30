"""Academy emails (English and Spanish), in the shared mailer layout."""

from __future__ import annotations

from pycaret_server import mailer

BRAND = "Mymlflow Learning"

_COPY = {
    "en": {
        "code_subject": "Your Mymlflow Learning code: {code}",
        "code_heading": "Your verification code",
        "code_intro": "Hi {first}, use this code to confirm your email on Mymlflow Learning:",
        "code_expiry": "The code works once and expires in {minutes} minutes.",
        "ignore": "If you did not ask for this, you can ignore this email; nothing changes.",
        "cert_subject": "Your Mymlflow user certificate",
        "cert_heading": "Congratulations, {first}!",
        "cert_intro": "You passed the Mymlflow user certification exam ({course}) with {score} %. Your certificate is attached as a PDF, and anyone can verify it with the ID {code}.",
        "cert_id": "Certificate ID: {code}",
        "cert_cta": "View my certificate",
        "cert_footer": "You get this email because this address was used for the Mymlflow certification.",
        "hint": "If the button does not work, paste this link into your browser:",
    },
    "es": {
        "code_subject": "Tu código de Mymlflow Learning: {code}",
        "code_heading": "Tu código de verificación",
        "code_intro": "Hola, {first}: usa este código para confirmar tu correo en Mymlflow Learning:",
        "code_expiry": "El código funciona una sola vez y caduca en {minutes} minutos.",
        "ignore": "Si no lo has pedido tú, ignora este correo; no cambia nada.",
        "cert_subject": "Tu certificado de usuario de Mymlflow",
        "cert_heading": "¡Felicidades, {first}!",
        "cert_intro": "Aprobaste el examen de certificación de usuario de Mymlflow ({course}) con {score} %. Tu certificado va adjunto en PDF, y cualquiera puede verificarlo con el código {code}.",
        "cert_id": "Código del certificado: {code}",
        "cert_cta": "Ver mi certificado",
        "cert_footer": "Recibes este correo porque esta dirección se usó en la certificación de Mymlflow.",
        "hint": "Si el botón no funciona, pega este enlace en tu navegador:",
    },
}


def _first(name: str) -> str:
    return (name.split() or [""])[0][:40] or "there"


def code_message(*, locale: str, name: str, code: str, ttl_minutes: int) -> tuple[str, str, str]:
    """Return ``(subject, text, html)`` for a 6-digit email code."""
    c = _COPY.get(locale, _COPY["en"])
    intro = c["code_intro"].format(first=_first(name))
    expiry = c["code_expiry"].format(minutes=ttl_minutes)
    text = f"{intro}\n\n{code}\n\n{expiry}\n{c['ignore']}\n\n{BRAND}\n"
    page = mailer.render_html(
        brand=BRAND,
        heading=c["code_heading"],
        paragraphs=[intro, code, expiry, c["ignore"]],
    )
    return c["code_subject"].format(code=code), text, page


def certificate_message(
    *, locale: str, name: str, course_title: str, code: str, verify_url: str, score: float
) -> tuple[str, str, str]:
    """Return ``(subject, text, html)`` for the "you passed" mail (PDF attached)."""
    c = _COPY.get(locale, _COPY["en"])
    heading = c["cert_heading"].format(first=_first(name))
    intro = c["cert_intro"].format(course=course_title, score=round(score * 100), code=code)
    ident = c["cert_id"].format(code=code)
    text = (
        f"{heading}\n\n{intro}\n\n{ident}\n{c['cert_cta']}: {verify_url}\n\n"
        f"{c['cert_footer']}\n{BRAND}\n"
    )
    page = mailer.render_html(
        brand=BRAND,
        heading=heading,
        paragraphs=[intro, ident, c["cert_footer"]],
        cta=(c["cert_cta"], verify_url),
        link_hint=c["hint"],
    )
    return c["cert_subject"], text, page
