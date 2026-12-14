"""Dashboard colour themes: eight series colours and a card tone per theme (the web app, the public page and the export share them)."""

from __future__ import annotations

from typing import Any

#: id -> series colours (colour-blind aware order in ``default`` and ``contrast``).
THEMES: dict[str, dict[str, Any]] = {
    "default": {
        "label": {"en": "Default", "es": "Predeterminado"},
        "colors": ["#2563eb", "#16a34a", "#d97706", "#9333ea", "#dc2626", "#0891b2", "#db2777", "#65a30d"],
    },
    "ocean": {
        "label": {"en": "Ocean", "es": "Océano"},
        "colors": ["#0369a1", "#0891b2", "#0d9488", "#38bdf8", "#1d4ed8", "#14b8a6", "#6366f1", "#0ea5e9"],
    },
    "forest": {
        "label": {"en": "Forest", "es": "Bosque"},
        "colors": ["#166534", "#65a30d", "#ca8a04", "#78350f", "#15803d", "#a16207", "#4d7c0f", "#854d0e"],
    },
    "sunset": {
        "label": {"en": "Sunset", "es": "Atardecer"},
        "colors": ["#c2410c", "#db2777", "#ca8a04", "#7c3aed", "#dc2626", "#ea580c", "#be185d", "#9a3412"],
    },
    "mono": {
        "label": {"en": "Monochrome", "es": "Monocromo"},
        "colors": ["#18181b", "#52525b", "#a1a1aa", "#3f3f46", "#71717a", "#d4d4d8", "#27272a", "#8b8b93"],
    },
    "contrast": {
        "label": {"en": "High contrast", "es": "Alto contraste"},
        "colors": ["#000000", "#d00000", "#0057b8", "#007a33", "#8a2be2", "#b35900", "#006b6b", "#6b6b6b"],
    },
}
TONE_COLORS = {"good": "#15803d", "warn": "#b45309", "bad": "#b91c1c", "info": "#1d4ed8", "muted": "#71717a"}


def colors(theme: dict[str, Any] | None) -> list[str]:
    """The series colours of a dashboard's ``theme`` (the accent replaces the first colour)."""
    base = list(THEMES.get((theme or {}).get("palette", "default"), THEMES["default"])["colors"])
    accent = (theme or {}).get("accent")
    if accent:
        base[0] = accent
    return base


def catalog() -> list[dict[str, Any]]:
    return [{"id": k, "label": v["label"], "colors": v["colors"]} for k, v in THEMES.items()]
