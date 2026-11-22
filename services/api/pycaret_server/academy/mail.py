"""Academy emails (English and Spanish), in the shared mailer layout."""

from __future__ import annotations

from pycaret_server import mailer

BRAND = "Mlflow Learning"

_COPY = {
    "en": {
        "subject_new": "Confirm your email for Mlflow Learning",
        "subject_signin": "Your sign-in link for Mlflow Learning",
        "heading_new": "Confirm your email",
        "heading_signin": "Sign in to Mlflow Learning",
        "intro_new": "Hi {first}, confirm this address to finish creating your Mlflow Learning account. The link also signs you in.",
        "intro_signin": "Hi {first}, use this link to sign in to Mlflow Learning and pick up your courses where you left them.",
        "cta_new": "Confirm and sign in",
        "cta_signin": "Sign in",
        "expiry": "The link works once and expires in {minutes} minutes. No password needed.",
        "ignore": "If you did not ask for this, you can ignore this email; nothing changes.",
        "hint": "If the button does not work, paste this link into your browser:",
        "link": "Sign in",
    },
    "es": {
        "subject_new": "Confirma tu correo para Mlflow Learning",
        "subject_signin": "Tu enlace para entrar en Mlflow Learning",
        "heading_new": "Confirma tu correo",
        "heading_signin": "Entra en Mlflow Learning",
        "intro_new": "Hola, {first}: confirma esta dirección para terminar de crear tu cuenta de Mlflow Learning. El enlace también inicia tu sesión.",
        "intro_signin": "Hola, {first}: usa este enlace para entrar en Mlflow Learning y seguir tus cursos donde los dejaste.",
        "cta_new": "Confirmar y entrar",
        "cta_signin": "Entrar",
        "expiry": "El enlace funciona una sola vez y caduca en {minutes} minutos. No necesitas contraseña.",
        "ignore": "Si no lo has pedido tú, ignora este correo; no cambia nada.",
        "hint": "Si el botón no funciona, pega este enlace en tu navegador:",
        "link": "Entrar",
    },
}


def magic_link_message(
    *, locale: str, name: str, link: str, ttl_minutes: int, new_account: bool
) -> tuple[str, str, str]:
    """Return ``(subject, text, html)`` for a sign-up or sign-in link."""
    c = _COPY.get(locale, _COPY["en"])
    kind = "new" if new_account else "signin"
    first = (name.split() or [""])[0][:40] or "there"
    intro = c[f"intro_{kind}"].format(first=first)
    expiry = c["expiry"].format(minutes=ttl_minutes)
    text = f"{intro}\n\n{c['link']}: {link}\n\n{expiry}\n{c['ignore']}\n\n{BRAND}\n"
    page = mailer.render_html(
        brand=BRAND,
        heading=c[f"heading_{kind}"],
        paragraphs=[intro, expiry, c["ignore"]],
        cta=(c[f"cta_{kind}"], link),
        link_hint=c["hint"],
    )
    return c[f"subject_{kind}"], text, page
