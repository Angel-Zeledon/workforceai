"""A small YAML subset reader for project files (``mymlflow.yaml`` and ``MLproject``).

The SDK keeps ``httpx`` as its only runtime dependency, so project files are read by
this parser. It accepts what people write in those files and nothing more:

* block mappings and block sequences (spaces only), nested to any depth;
* single-line flow collections ``[a, b]`` and ``{a: 1, b: [x]}``;
* plain, single-quoted and double-quoted scalars (``null``/``~``, ``true``/``false``,
  integers and floats are typed; everything else is a string);
* literal ``|`` and folded ``>`` block scalars (chomping marks are accepted and ignored);
* ``#`` comments and a leading ``---``.

Anchors, tags, merge keys, multi-line plain scalars and several documents are refused with
a line number rather than guessed at.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

MAX_DEPTH = 40
_INT = re.compile(r"^[-+]?\d+$")
_FLOAT = re.compile(r"^[-+]?(\d+\.\d*|\.\d+|\d+)([eE][-+]?\d+)?$")
_BLOCK = re.compile(r"^[|>][+-]?\d*$")


class YamlError(ValueError):
    """The text is not in the supported YAML subset (``line`` is 1-based)."""

    def __init__(self, message: str, line: int | None = None) -> None:
        super().__init__(f"line {line}: {message}" if line else message)
        self.line = line


@dataclass
class _Line:
    no: int
    indent: int
    text: str


def loads(text: str) -> Any:
    """Parse ``text``; an empty document is ``None``."""
    if text.startswith("﻿"):
        text = text[1:]
    raw = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    lines: list[_Line] = []
    for no, line in enumerate(raw, start=1):
        if "\t" in line[: len(line) - len(line.lstrip())]:
            raise YamlError("tabs cannot be used for indentation", no)
        body = _strip_comment(line).rstrip()
        if not body.strip():
            continue
        if body.strip() == "---" and not lines:
            continue
        if body.strip() in ("---", "...") or body.startswith(("--- ", "... ")):
            raise YamlError("only one document per file is supported", no)
        lines.append(_Line(no, len(body) - len(body.lstrip(" ")), body.strip()))
    if not lines:
        return None
    return _Parser(lines, raw).document()


def _strip_comment(line: str) -> str:
    quote = ""
    for i, ch in enumerate(line):
        if quote:
            if ch == "\\" and quote == '"':
                continue
            if ch == quote:
                quote = ""
        elif ch in "'\"" and (i == 0 or line[i - 1] in " \t[{,:-"):
            quote = ch
        elif ch == "#" and (i == 0 or line[i - 1] in " \t"):
            return line[:i]
    return line


def _split_key(text: str) -> tuple[str, str] | None:
    """``("key", "rest")`` for ``key: rest`` / ``key:``; ``None`` when ``text`` is not a mapping entry."""
    if not text or text[0] in "[{":
        return None
    depth = 0
    quote = ""
    for i, ch in enumerate(text):
        if quote:
            if ch == quote:
                quote = ""
            continue
        if ch in "'\"" and (i == 0 or text[i - 1] in " ,[{"):
            quote = ch
        elif ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
        elif ch == ":" and depth == 0 and (i + 1 == len(text) or text[i + 1] == " "):
            return text[:i].strip(), text[i + 1 :].strip()
    return None


def _unquote_double(s: str, no: int) -> str:
    out: list[str] = []
    i = 0
    esc = {"n": "\n", "t": "\t", "r": "\r", "0": "\0", '"': '"', "\\": "\\", "/": "/", " ": " "}
    while i < len(s):
        ch = s[i]
        if ch == "\\":
            i += 1
            if i >= len(s):
                raise YamlError("unfinished escape", no)
            if s[i] in esc:
                out.append(esc[s[i]])
            elif s[i] == "x" and i + 2 < len(s) + 0 and re.fullmatch(r"[0-9a-fA-F]{2}", s[i + 1 : i + 3]):
                out.append(chr(int(s[i + 1 : i + 3], 16)))
                i += 2
            elif s[i] == "u" and re.fullmatch(r"[0-9a-fA-F]{4}", s[i + 1 : i + 5]):
                out.append(chr(int(s[i + 1 : i + 5], 16)))
                i += 4
            else:
                raise YamlError(f"unknown escape \\{s[i]}", no)
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def scalar(text: str, no: int = 0) -> Any:
    """One scalar or single-line flow collection."""
    text = text.strip()
    if not text:
        return None
    if text[0] in "[{":
        value, pos = _flow(text, 0, no, 0)
        if text[pos:].strip():
            raise YamlError("unexpected text after the closing bracket", no)
        return value
    if text[0] in "&*!":
        raise YamlError("anchors, aliases and tags are not supported", no)
    if text[0] == '"':
        if len(text) < 2 or text[-1] != '"':
            raise YamlError("unterminated double-quoted string", no)
        return _unquote_double(text[1:-1], no)
    if text[0] == "'":
        if len(text) < 2 or text[-1] != "'":
            raise YamlError("unterminated single-quoted string", no)
        return text[1:-1].replace("''", "'")
    if text in ("~", "null", "Null", "NULL"):
        return None
    if text in ("true", "True", "TRUE"):
        return True
    if text in ("false", "False", "FALSE"):
        return False
    if _INT.match(text):
        return int(text)
    if _FLOAT.match(text):
        return float(text)
    if text in (".inf", "+.inf"):
        return float("inf")
    if text == "-.inf":
        return float("-inf")
    return text


def _flow(text: str, pos: int, no: int, depth: int) -> tuple[Any, int]:
    if depth > MAX_DEPTH:
        raise YamlError("too deeply nested", no)
    n = len(text)

    def skip(p: int) -> int:
        while p < n and text[p] == " ":
            p += 1
        return p

    def token(p: int, stops: str) -> tuple[Any, int]:
        p = skip(p)
        if p >= n:
            raise YamlError("unterminated flow collection", no)
        if text[p] in "[{":
            return _flow(text, p, no, depth + 1)
        if text[p] in "'\"":
            q = text[p]
            j = p + 1
            while j < n:
                if text[j] == "\\" and q == '"':
                    j += 2
                    continue
                if text[j] == q:
                    if q == "'" and j + 1 < n and text[j + 1] == "'":
                        j += 2
                        continue
                    break
                j += 1
            else:
                raise YamlError("unterminated string in flow collection", no)
            return scalar(text[p : j + 1], no), j + 1
        j = p
        while j < n and text[j] not in stops:
            if text[j] == ":" and ":" in stops and (j + 1 >= n or text[j + 1] in " ,]}"):
                break
            j += 1
        return scalar(text[p:j], no), j

    if text[pos] == "[":
        items: list[Any] = []
        pos = skip(pos + 1)
        if pos < n and text[pos] == "]":
            return items, pos + 1
        while True:
            value, pos = token(pos, ",]")
            items.append(value)
            pos = skip(pos)
            if pos >= n:
                raise YamlError("unterminated flow sequence", no)
            if text[pos] == ",":
                pos = skip(pos + 1)
                if pos < n and text[pos] == "]":
                    return items, pos + 1
                continue
            if text[pos] == "]":
                return items, pos + 1
            raise YamlError("expected , or ] in flow sequence", no)
    mapping: dict[str, Any] = {}
    pos = skip(pos + 1)
    if pos < n and text[pos] == "}":
        return mapping, pos + 1
    while True:
        key, pos = token(pos, ":,}")
        pos = skip(pos)
        if pos >= n or text[pos] != ":":
            raise YamlError("expected : in flow mapping", no)
        value, pos = token(pos + 1, ",}")
        if not isinstance(key, (str, int, float, bool)) and key is not None:
            raise YamlError("a mapping key must be a scalar", no)
        k = str(key)
        if k in mapping:
            raise YamlError(f"duplicate key {k!r}", no)
        mapping[k] = value
        pos = skip(pos)
        if pos >= n:
            raise YamlError("unterminated flow mapping", no)
        if text[pos] == ",":
            pos = skip(pos + 1)
            if pos < n and text[pos] == "}":
                return mapping, pos + 1
            continue
        if text[pos] == "}":
            return mapping, pos + 1
        raise YamlError("expected , or } in flow mapping", no)


class _Parser:
    def __init__(self, lines: list[_Line], raw: list[str]) -> None:
        self.lines = lines
        self.raw = raw
        self.i = 0

    def document(self) -> Any:
        value = self.node(self.lines[0].indent, 0)
        if self.i < len(self.lines):
            raise YamlError("unexpected content (check the indentation)", self.lines[self.i].no)
        return value

    def node(self, indent: int, depth: int) -> Any:
        if depth > MAX_DEPTH:
            raise YamlError("too deeply nested", self.lines[self.i].no)
        cur = self.lines[self.i]
        if cur.text == "-" or cur.text.startswith("- "):
            return self.sequence(cur.indent, depth)
        if _split_key(cur.text) is not None:
            return self.mapping(cur.indent, depth)
        self.i += 1
        if cur.text[0] in "|>" and _BLOCK.match(cur.text):
            return self.block_scalar(cur, cur.indent - 1, cur.text)
        return scalar(cur.text, cur.no)

    def mapping(self, indent: int, depth: int) -> dict[str, Any]:
        out: dict[str, Any] = {}
        while self.i < len(self.lines):
            cur = self.lines[self.i]
            if cur.indent < indent:
                break
            if cur.indent > indent:
                raise YamlError("unexpected indentation", cur.no)
            if cur.text == "-" or cur.text.startswith("- "):
                raise YamlError("a list item where a key was expected", cur.no)
            kv = _split_key(cur.text)
            if kv is None:
                raise YamlError("expected 'key: value'", cur.no)
            key_text, rest = kv
            key = scalar(key_text, cur.no) if key_text[:1] in "'\"" else key_text
            if key_text == "<<":
                raise YamlError("merge keys are not supported", cur.no)
            key = str(key)
            if key in out:
                raise YamlError(f"duplicate key {key!r}", cur.no)
            self.i += 1
            if rest == "":
                nxt = self.lines[self.i] if self.i < len(self.lines) else None
                if nxt is not None and nxt.indent > indent:
                    out[key] = self.node(nxt.indent, depth + 1)
                elif nxt is not None and nxt.indent == indent and (nxt.text == "-" or nxt.text.startswith("- ")):
                    out[key] = self.sequence(indent, depth + 1)
                else:
                    out[key] = None
            elif rest[0] in "|>" and _BLOCK.match(rest):
                out[key] = self.block_scalar(cur, indent, rest)
            else:
                nxt = self.lines[self.i] if self.i < len(self.lines) else None
                if nxt is not None and nxt.indent > indent and rest[0] not in "[{\"'":
                    raise YamlError("multi-line plain values are not supported; quote the value or use |", nxt.no)
                out[key] = scalar(rest, cur.no)
        return out

    def sequence(self, indent: int, depth: int) -> list[Any]:
        out: list[Any] = []
        while self.i < len(self.lines):
            cur = self.lines[self.i]
            if cur.indent < indent:
                break
            if cur.indent > indent:
                raise YamlError("unexpected indentation", cur.no)
            if not (cur.text == "-" or cur.text.startswith("- ")):
                break
            rest = cur.text[1:].lstrip(" ")
            offset = len(cur.text) - len(rest)
            if rest == "":
                self.i += 1
                nxt = self.lines[self.i] if self.i < len(self.lines) else None
                if nxt is not None and nxt.indent > indent:
                    out.append(self.node(nxt.indent, depth + 1))
                else:
                    out.append(None)
            elif rest[0] in "|>" and _BLOCK.match(rest):
                self.i += 1
                out.append(self.block_scalar(cur, indent, rest))
            elif _split_key(rest) is not None:
                # "- key: v" starts a mapping whose keys line up after the dash.
                self.lines[self.i] = _Line(cur.no, indent + offset, rest)
                out.append(self.mapping(indent + offset, depth + 1))
            elif rest == "-" or rest.startswith("- "):
                self.lines[self.i] = _Line(cur.no, indent + offset, rest)
                out.append(self.sequence(indent + offset, depth + 1))
            else:
                self.i += 1
                out.append(scalar(rest, cur.no))
        return out

    def block_scalar(self, head: _Line, parent_indent: int, indicator: str) -> str:
        """Consume the raw lines more indented than the key that opened the block."""
        folded = indicator[0] == ">"
        keep = "+" in indicator
        collected: list[str] = []
        n = head.no  # raw index of the first line after the header (0-based == head.no)
        base: int | None = None
        while n < len(self.raw):
            line = self.raw[n]
            if not line.strip():
                collected.append("")
                n += 1
                continue
            ind = len(line) - len(line.lstrip(" "))
            if ind <= parent_indent:
                break
            if base is None:
                base = ind
            collected.append(line[min(base, ind) :])
            n += 1
        while self.i < len(self.lines) and self.lines[self.i].no <= n:
            self.i += 1
        while collected and collected[-1] == "":
            collected.pop()
        if not collected:
            return ""
        if folded:
            paras: list[str] = []
            cur: list[str] = []
            for ln in collected:
                if ln == "":
                    paras.append(" ".join(cur))
                    cur = []
                else:
                    cur.append(ln.strip())
            paras.append(" ".join(cur))
            text = "\n".join(paras)
        else:
            text = "\n".join(collected)
        return text + ("\n" if keep or indicator[0] in "|>" else "")
