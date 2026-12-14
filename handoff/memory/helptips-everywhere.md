---
name: helptips-everywhere
description: "Owner wants a \"(?)\" hover/focus help tip next to almost every concept in the web app (en+es, ≤320 chars)"
metadata:
  node_type: memory
  type: feedback
  originSessionId: b75675fa-25b5-4012-83a4-6e659de9346c
  modified: 2026-12-14T01:35:25.024Z
---

Owner, 2026-12-13: "deja todo tipo de cosas así como esos detalles en cajitas que salgan al hacer hover en un icono '(?)' a la par de cada cosa, eso para la mayoría de los conceptos de la app".

**Why:** the explanations of concepts should live in the UI itself, beside each thing, not only in the docs.

**How to apply:**
- Every new or changed screen puts a HelpTip "(?)" beside each concept: fields, metrics, settings, badges, column headers, jargon.
- The text is in English and Spanish, at most 320 characters, and in plain language.
- The tip opens on hover, keyboard focus and tap.
- Place it next to the label, never inside the `<label>`; for form fields use HelpLabel.
- Put this rule in every web brief for agents.

A sweep of the existing app was started on branch feat/studio-v2-helptips (2026-12-13).

Related: [[owner-preferences]], [[studio-v2-effort]]
