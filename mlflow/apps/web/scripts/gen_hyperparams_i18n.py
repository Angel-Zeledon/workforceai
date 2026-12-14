"""Generate the web UI's ``hyperparams`` translation catalogues.

The hyperparameter "?" tooltips show text the engine derives at runtime
(``describe_model`` / ``list_steps``: docstring prose, valid ranges, effect
notes). That text is English. This script snapshots it into a web catalogue
so the UI can show a Spanish version:

* ``src/i18n/locales/en/hyperparams.json``: the engine's English text, keyed by
  stable ids. Fully generated; never edit it by hand.
* ``src/i18n/locales/es/hyperparams.json``: the same keys, filled from the
  translation memory ``scripts/hyperparams.es-memory.json`` (English sentence
  -> Spanish sentence). A sentence shared by many models is translated once.

Key shape::

    models.<task>.<model_id>.<param>.what            long_description or description
    models.<task>.<model_id>.<param>.validRange
    models.<task>.<model_id>.<param>.effect.increase | decrease | on | off | text | condition
    models.<task>.<model_id>.<param>.effect.options.<value>
    steps.<step_id>.<param>.description
    setup.<param>.description                    describe_setup_params (Experiment form)
    stepCards.<step_id>.name | description       the step's catalogue name and one-liner
    families.<family>                            algorithm family headers (model_family)

Run from the repo root, in an environment with the task extras installed
(``uv sync --all-packages --all-extras --no-extra deep --no-extra deep-torch
--no-extra deep-keras --no-extra text``)::

    uv run python apps/web/scripts/gen_hyperparams_i18n.py           # write both files
    uv run python apps/web/scripts/gen_hyperparams_i18n.py --check   # CI-style: fail on drift

New English sentences are added to the memory with an empty value and the
script exits non-zero; translate them there and run it again. The web test
``src/i18n/hyperparams.test.ts`` fails while any English key has no Spanish
twin. Models whose library is not importable here (``xgboost``, ``lightgbm``,
``catboost`` are not in any extra) keep their previous entries instead of
being dropped; ``--prune`` drops them. To refresh those models, install the
libraries first (``uv pip install xgboost lightgbm catboost``) and run with
``uv run --no-sync``.
"""

from __future__ import annotations

import argparse
import json
import sys
import warnings
from pathlib import Path
from typing import Any

WEB = Path(__file__).resolve().parent.parent
EN_FILE = WEB / "src" / "i18n" / "locales" / "en" / "hyperparams.json"
ES_FILE = WEB / "src" / "i18n" / "locales" / "es" / "hyperparams.json"
MEMORY_FILE = WEB / "scripts" / "hyperparams.es-memory.json"

_EFFECT_TEXT_FIELDS = ("increase", "decrease", "on", "off", "text", "condition")


def _param_entry(card: dict[str, Any], what_field: str) -> dict[str, Any]:
    """The translatable text of one parameter card, as the UI renders it."""
    entry: dict[str, Any] = {}
    if what_field == "what":
        what = card.get("long_description") or card.get("description")
    else:
        what = card.get("description")
    if what:
        entry[what_field] = what
    if card.get("valid_range"):
        entry["validRange"] = card["valid_range"]
    effect = card.get("effect") or None
    if effect:
        out: dict[str, Any] = {}
        for field in _EFFECT_TEXT_FIELDS:
            if effect.get(field):
                out[field] = effect[field]
        options = {k: v for k, v in (effect.get("options") or {}).items() if v}
        if options:
            out["options"] = options
        if out:
            entry["effect"] = out
    return entry


def _models(previous: dict[str, Any], prune: bool) -> dict[str, Any]:
    from pycaret.api.describe import describe_model, list_models
    from pycaret.core.tasks import TaskType

    out: dict[str, Any] = {}
    kept: list[str] = []
    for task in TaskType:
        try:
            cards = list_models(task)
        except Exception as exc:  # noqa: BLE001 — a missing task extra
            sys.exit(f"cannot list {task.value} models ({exc}); install the task extras")
        by_model: dict[str, Any] = {}
        for model in cards:
            params: dict[str, Any] = {}
            try:
                card = describe_model(task, model.id)
                for p in card.hyperparameters:
                    entry = _param_entry(p.to_dict(), "what")
                    if entry:
                        params[p.name] = entry
            except Exception as exc:  # noqa: BLE001
                print(f"warning: {task.value}/{model.id}: {exc}", file=sys.stderr)
            if not params:
                # Library not importable here: keep what an earlier run recorded.
                params = previous.get(task.value, {}).get(model.id, {})
            if params:
                by_model[model.id] = params
        if not prune:
            # Models of an optional library missing here (xgboost, lightgbm,
            # catboost...) are absent from the listing: keep their entries.
            for model_id, params in previous.get(task.value, {}).items():
                if model_id not in by_model:
                    by_model[model_id] = params
                    kept.append(f"{task.value}/{model_id}")
        out[task.value] = by_model
    if kept:
        print(
            f"kept {len(kept)} models this environment does not list (use --prune to drop): "
            + ", ".join(kept),
            file=sys.stderr,
        )
    return out


def _steps() -> dict[str, Any]:
    from pycaret.api.describe import list_steps

    out: dict[str, Any] = {}
    for step in list_steps():
        params = {}
        for p in step.param_schema:
            entry = _param_entry(p.to_dict(), "description")
            if entry:
                params[p.name] = entry
        if params:
            out[step.id] = params
    return out


def _setup() -> dict[str, Any]:
    """Description (and any range / effect text) of every ``setup(...)`` parameter.

    The Experiment form shows these under its labels. A parameter's text is the
    same for every task that has it, so the first one seen is kept.
    """
    from pycaret.api.describe import describe_setup_params
    from pycaret.core.tasks import TaskType

    out: dict[str, Any] = {}
    for task in TaskType:
        for p in describe_setup_params(task).parameters:
            if p.name in out:
                continue
            entry = _param_entry(p.to_dict(), "description")
            if entry:
                out[p.name] = entry
    return out


def _step_cards() -> dict[str, Any]:
    """Name and one-line description of every step: the Studio catalogue text."""
    from pycaret.api.describe import list_steps

    return {
        step.id: {k: v for k, v in (("name", step.name), ("description", step.description)) if v}
        for step in list_steps()
    }


def _families() -> dict[str, str]:
    """Algorithm family names shown as group headers in the Algorithms step."""
    from pycaret.api.catalogue import _FAMILY_RULES

    names = [family for family, _ in _FAMILY_RULES]
    return {name: name for name in names}


def _check_keys(tree: dict[str, Any], path: str = "") -> None:
    """i18next splits keys on ``.`` and ``:``; ids must not contain them.

    Effect option values are exempt: the UI reads the ``options`` object whole.
    """
    for key, value in tree.items():
        here = f"{path}.{key}" if path else key
        if not path.endswith("options") and ("." in key or ":" in key):
            sys.exit(f"key segment {here!r} contains '.' or ':'")
        if isinstance(value, dict):
            _check_keys(value, here)


def _strings(tree: dict[str, Any]) -> set[str]:
    found: set[str] = set()
    for value in tree.values():
        if isinstance(value, dict):
            found |= _strings(value)
        else:
            found.add(value)
    return found


def _translate(tree: dict[str, Any], memory: dict[str, str]) -> dict[str, Any]:
    """Mirror ``tree`` with every English leaf replaced by its Spanish twin.

    Leaves without a translation are left out, which the web parity test
    reports key by key.
    """
    out: dict[str, Any] = {}
    for key, value in tree.items():
        if isinstance(value, dict):
            sub = _translate(value, memory)
            if sub:
                out[key] = sub
        elif memory.get(value):
            out[key] = memory[value]
    return out


def _dump(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--check",
        action="store_true",
        help="write nothing; exit 1 if the catalogues or the memory are out of date",
    )
    parser.add_argument(
        "--keep-models",
        action="store_true",
        help="reuse the recorded model entries instead of listing models (no task extras needed)",
    )
    parser.add_argument(
        "--prune",
        action="store_true",
        help="drop models this environment does not list instead of keeping their entries",
    )
    args = parser.parse_args()
    warnings.filterwarnings("ignore")

    previous = json.loads(EN_FILE.read_text("utf-8")) if EN_FILE.exists() else {}
    models = (
        previous.get("models", {})
        if args.keep_models
        else _models(previous.get("models", {}), args.prune)
    )
    en = {
        "models": models,
        "steps": _steps(),
        "setup": _setup(),
        "stepCards": _step_cards(),
        "families": _families(),
    }
    _check_keys(en)

    old_memory: dict[str, str] = (
        json.loads(MEMORY_FILE.read_text("utf-8")) if MEMORY_FILE.exists() else {}
    )
    english = _strings(en)
    memory = {s: old_memory.get(s, "") for s in sorted(english)}
    missing = sorted(s for s, v in memory.items() if not v)
    es = _translate(en, memory)

    outputs = {EN_FILE: _dump(en), ES_FILE: _dump(es), MEMORY_FILE: _dump(memory)}
    stale = [p for p, text in outputs.items() if not p.exists() or p.read_text("utf-8") != text]
    if args.check:
        for p in stale:
            print(f"out of date: {p.relative_to(WEB)}", file=sys.stderr)
    else:
        for p, text in outputs.items():
            p.write_text(text, encoding="utf-8", newline="\n")

    n_params = sum(len(m) for t in en["models"].values() for m in t.values())
    n_step_params = sum(len(s) for s in en["steps"].values())
    print(
        f"{n_params} model parameters, {n_step_params} step parameters, "
        f"{len(english)} distinct English strings, {len(missing)} untranslated"
    )
    for s in missing[:20]:
        print(f"  untranslated: {s[:100]}", file=sys.stderr)
    return 1 if missing or (args.check and stale) else 0


if __name__ == "__main__":
    raise SystemExit(main())
