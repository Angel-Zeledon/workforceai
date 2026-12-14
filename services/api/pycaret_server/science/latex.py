"""A LaTeX-subset to presentation-MathML converter (own code, no TeX engine, no eval).

Covers what scientific formulas use daily: fractions, roots, super/subscripts, big operators with
limits, Greek letters, common relations and operators, ``\\left \\right`` delimiters, ``\\text``,
``\\mathrm``, matrices (``matrix``, ``pmatrix``, ``bmatrix``) and named functions. Anything it does
not know is shown as text (never dropped, never executed). Output contains only MathML elements
and escaped text.
"""

from __future__ import annotations

import re
from html import escape

MAX_CHARS = 8000
MAX_DEPTH = 40
NS = "http://www.w3.org/1998/Math/MathML"
_TOK = re.compile(r"\\[A-Za-z]+|\\.|[{}^_&]|\s+|[0-9]+(?:\.[0-9]+)?|.", re.S)

_GREEK = {n: ch for n, ch in zip(
    "alpha beta gamma delta epsilon varepsilon zeta eta theta vartheta iota kappa lambda mu nu xi pi rho sigma tau upsilon phi varphi chi psi omega "
    "Gamma Delta Theta Lambda Xi Pi Sigma Upsilon Phi Psi Omega".split(),
    "αβγδεεζηθϑικλμνξπρστυφφχψωΓΔΘΛΞΠΣΥΦΨΩ", strict=True)}
_SYMS = {
    "cdot": "⋅", "times": "×", "pm": "±", "mp": "∓", "leq": "≤", "le": "≤", "geq": "≥", "ge": "≥", "neq": "≠", "ne": "≠",
    "approx": "≈", "sim": "∼", "propto": "∝", "equiv": "≡", "infty": "∞", "partial": "∂", "nabla": "∇", "to": "→",
    "rightarrow": "→", "leftarrow": "←", "Rightarrow": "⇒", "Leftrightarrow": "⇔", "in": "∈", "notin": "∉",
    "subset": "⊂", "cup": "∪", "cap": "∩", "forall": "∀", "exists": "∃", "ldots": "…", "cdots": "⋯", "degree": "°",
    "circ": "∘", "hbar": "ℏ", "ell": "ℓ", "langle": "⟨", "rangle": "⟩", "div": "÷", "ll": "≪", "gg": "≫",
}
_FUNCS = {"sin", "cos", "tan", "cot", "sec", "csc", "arcsin", "arccos", "arctan", "sinh", "cosh", "tanh", "exp", "log", "ln",
          "lg", "det", "dim", "min", "max", "sup", "inf", "lim", "gcd", "Pr", "arg", "deg", "ker"}
_BIG = {"sum": "∑", "prod": "∏", "int": "∫", "iint": "∬", "oint": "∮", "bigcup": "⋃", "bigcap": "⋂"}
_ENVS = {"matrix": ("", ""), "pmatrix": ("(", ")"), "bmatrix": ("[", "]"), "vmatrix": ("|", "|"), "cases": ("{", "")}


class _P:
    def __init__(self, toks: list[str]) -> None:
        self.t, self.i, self.depth = toks, 0, 0

    def peek(self) -> str | None:
        while self.i < len(self.t) and self.t[self.i].isspace():
            self.i += 1
        return self.t[self.i] if self.i < len(self.t) else None

    def take(self) -> str:
        tok = self.peek()
        assert tok is not None
        self.i += 1
        return tok

    def seq(self, stop: set[str] | None = None) -> str:
        out: list[str] = []
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise ValueError("depth")
        while (tok := self.peek()) is not None and not (stop and tok in stop):
            out.append(self.script(self.atom()))
        self.depth -= 1
        return "".join(out)

    def group(self) -> str:
        if self.peek() == "{":
            self.take()
            inner = self.seq({"}"})
            if self.peek() == "}":
                self.take()
            return inner
        tok = self.peek()
        if tok is None:
            return ""
        return self.script(self.atom(), scripts=False)

    def script(self, base: str, scripts: bool = True, kind: str = "") -> str:
        if not scripts:
            return base
        sub = sup = None
        while self.peek() in ("^", "_"):
            op = self.take()
            arg = self.group()
            if op == "^":
                sup = arg
            else:
                sub = arg
        if sub is None and sup is None:
            return base
        if kind == "under":
            return (f"<munderover>{base}<mrow>{sub or ''}</mrow><mrow>{sup}</mrow></munderover>" if sub is not None and sup is not None
                    else f"<munder>{base}<mrow>{sub}</mrow></munder>" if sub is not None else f"<mover>{base}<mrow>{sup}</mrow></mover>")
        if sub is not None and sup is not None:
            return f"<msubsup>{base}<mrow>{sub}</mrow><mrow>{sup}</mrow></msubsup>"
        if sub is not None:
            return f"<msub>{base}<mrow>{sub}</mrow></msub>"
        return f"<msup>{base}<mrow>{sup}</mrow></msup>"

    def atom(self) -> str:
        tok = self.take()
        if tok == "{":
            self.i -= 1
            return f"<mrow>{self.group()}</mrow>"
        if tok in ("}", "&"):
            return ""
        if tok == "\\\\":
            return "<mspace linebreak='newline'/>"
        if tok[0] == "\\" and len(tok) > 1:
            return self.command(tok[1:])
        if tok[0].isdigit():
            return f"<mn>{escape(tok)}</mn>"
        if tok.isalpha():
            return f"<mi>{escape(tok)}</mi>"
        if tok in "+-=<>/*!,;:|()[].'":
            ch = {"-": "−", "*": "∗"}.get(tok, tok)
            return f"<mo>{escape(ch)}</mo>"
        return f"<mtext>{escape(tok)}</mtext>"

    def command(self, name: str) -> str:
        if name == "frac" or name in ("dfrac", "tfrac"):
            a = self.group()
            b = self.group()
            return f"<mfrac><mrow>{a}</mrow><mrow>{b}</mrow></mfrac>"
        if name == "sqrt":
            if self.peek() == "[":
                self.take()
                n = ""
                while self.peek() not in ("]", None):
                    n += self.take()
                if self.peek() == "]":
                    self.take()
                return f"<mroot><mrow>{self.group()}</mrow><mrow><mn>{escape(n)}</mn></mrow></mroot>"
            return f"<msqrt>{self.group()}</msqrt>"
        if name in _GREEK:
            return f"<mi>{_GREEK[name]}</mi>"
        if name in _SYMS:
            return f"<mo>{_SYMS[name]}</mo>"
        if name in _BIG:
            return self.script(f"<mo>{_BIG[name]}</mo>", kind="under" if name in ("sum", "prod", "bigcup", "bigcap") else "")
        if name in _FUNCS:
            return self.script(f"<mi>{name}</mi>", kind="under" if name in ("lim", "min", "max", "sup", "inf") else "")
        if name in ("text", "mathrm", "textrm", "operatorname", "mathbf", "mathit", "boldsymbol", "mathbb", "mathcal", "vec", "hat", "bar", "dot", "ddot", "tilde", "overline"):
            if self.peek() == "{":
                self.take()
                raw = ""
                depth = 1
                while self.i < len(self.t) and depth:
                    t = self.t[self.i]
                    self.i += 1
                    depth += (t == "{") - (t == "}")
                    if depth:
                        raw += t
                if name in ("text", "textrm"):
                    return f"<mtext>{escape(raw)}</mtext>"
                inner = _P(_TOK.findall(raw)).seq()
                if name in ("mathrm", "operatorname"):
                    return f"<mi mathvariant='normal'>{escape(raw)}</mi>"
                if name in ("mathbf", "boldsymbol"):
                    return f"<mstyle mathvariant='bold'>{inner}</mstyle>"
                accent = {"vec": "→", "hat": "^", "bar": "¯", "overline": "¯", "dot": "˙", "ddot": "¨", "tilde": "~"}.get(name)
                if accent:
                    return f"<mover><mrow>{inner}</mrow><mo>{accent}</mo></mover>"
                return f"<mrow>{inner}</mrow>"
            return ""
        if name in ("left", "right"):
            d = self.take() if self.peek() is not None else ""
            if d == ".":
                return ""
            d = {"\\{": "{", "\\}": "}", "\\|": "‖", "\\langle": "⟨", "\\rangle": "⟩"}.get(d, d)
            return f"<mo>{escape(d)}</mo>"
        if name in ("quad", "qquad", ",", ";", ":", "!", " "):
            return "<mspace width='1em'/>" if name in ("quad", "qquad") else "<mspace width='0.2em'/>"
        if name == "begin":
            env = self.group_text()
            rows: list[list[str]] = [[]]
            cell = ""
            while (tok := self.peek()) is not None:
                if tok == "\\end":
                    break
                if tok == "&":
                    self.take()
                    rows[-1].append(cell)
                    cell = ""
                elif tok == "\\\\":
                    self.take()
                    rows[-1].append(cell)
                    rows.append([])
                    cell = ""
                else:
                    cell += self.script(self.atom())
            if self.peek() == "\\end":
                self.take()
                self.group_text()
            rows[-1].append(cell)
            rows = [r for r in rows if any(c for c in r)]
            body = "".join("<mtr>" + "".join(f"<mtd>{c}</mtd>" for c in r) + "</mtr>" for r in rows)
            lo, hi = _ENVS.get(env, ("", ""))
            return (f"<mo>{lo}</mo>" if lo else "") + f"<mtable>{body}</mtable>" + (f"<mo>{hi}</mo>" if hi else "")
        if name in ("{", "}", "%", "&", "_", "#", "$"):
            return f"<mo>{escape(name)}</mo>"
        raw_cmd = "\\" + name
        return f"<mtext>{escape(raw_cmd)}</mtext>"

    def group_text(self) -> str:
        if self.peek() != "{":
            return ""
        self.take()
        s = ""
        while self.peek() not in ("}", None):
            s += self.take()
        if self.peek() == "}":
            self.take()
        return s


def to_mathml(latex: str, *, display: bool = False) -> str:
    """``<math>`` element for ``latex``; on any failure the source is returned as ``<mtext>``."""
    src = (latex or "")[:MAX_CHARS].strip()
    # \begin / \end arrive as commands: make "\end" a token of its own for the matrix loop.
    toks = _TOK.findall(src)
    try:
        body = _P(toks).seq()
    except (ValueError, RecursionError, AssertionError):
        body = f"<mtext>{escape(src)}</mtext>"
    d = " display='block'" if display else ""
    return f'<math xmlns="{NS}"{d}><mrow>{body}</mrow></math>'
