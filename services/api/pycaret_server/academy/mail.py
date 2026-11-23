"""Academy emails (English and Spanish), in the shared mailer layout."""

from __future__ import annotations

from pycaret_server import mailer

BRAND = "Mlflow Learning"

_COPY = {
    "en": {
        "code_subject": "Your Mlflow Learning code: {code}",
        "code_heading": "Your verification code",
        "code_intro": "Hi {first}, use this code to confirm your email on Mlflow Learning:",
        "code_expiry": "The code works once and expires in {minutes} minutes.",
        "ignore": "If you did not ask for this, you can ignore this email; nothing changes.",
        "cert_subject": "Your Mlflow certificate: {course}",
        "cert_heading": "You passed the exam",
        "cert_intro": "Congratulations, {first}. You passed the final exam of {course}. Your certificate is attached as a PDF.",
        "cert_id": "Certificate ID: {code}",
        "cert_verify": "Anyone can check it at the link below.",
        "cert_cta": "Verify the certificate",
        "hint": "If the button does not work, paste this link into your browser:",
    },
    "es": {
        "code_subject": "Tu código de Mlflow Learning: {code}",
        "code_heading": "Tu código de verificación",
        "code_intro": "Hola, {first}: usa este código para confirmar tu correo en Mlflow Learning:",
        "code_expiry": "El código funciona una sola vez y caduca en {minutes} minutos.",
        "ignore": "Si no lo has pedido tú, ignora este correo; no cambia nada.",
        "cert_subject": "Tu certificado de Mlflow: {course}",
        "cert_heading": "Has aprobado el examen",
        "cert_intro": "Enhorabuena, {first}. Has aprobado el examen final de {course}. Tu certificado va adjunto en PDF.",
        "cert_id": "ID del certificado: {code}",
        "cert_verify": "Cualquiera puede comprobarlo en el enlace de abajo.",
        "cert_cta": "Verificar el certificado",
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
        paragraphs=[intro, "  ".join(code), expiry, c["ignore"]],
    )
    return c["code_subject"].format(code=code), text, page


def certificate_message(
    *, locale: str, name: str, course_title: str, code: str, verify_url: str
) -> tuple[str, str, str]:
    """Return ``(subject, text, html)`` for the "you passed" mail (PDF attached)."""
    c = _COPY.get(locale, _COPY["en"])
    intro = c["cert_intro"].format(first=_first(name), course=course_title)
    ident = c["cert_id"].format(code=code)
    text = f"{intro}\n\n{ident}\n{c['cert_verify']} {verify_url}\n\n{BRAND}\n"
    page = mailer.render_html(
        brand=BRAND,
        heading=c["cert_heading"],
        paragraphs=[intro, ident, c["cert_verify"]],
        cta=(c["cert_cta"], verify_url),
        link_hint=c["hint"],
    )
    return c["cert_subject"].format(course=course_title), text, page
