"""Child process that turns texts into sentence embeddings (ONNX Runtime, CPU).

Run as a SCRIPT by ``python -I embed_child.py ...``: it imports nothing of the
server (no settings, no database, no secrets) and only the standard library,
numpy, onnxruntime and tokenizers. It talks to its parent through ONE channel:
length-prefixed JSON frames on stdin/stdout (``>I`` size + UTF-8 JSON). No
object serialisation, no ``multiprocessing`` connection.

This is containment, not a privilege boundary: it runs as the same user. What it
buys is a bounded process (address space, CPU seconds, no file writes, a parent
that kills it), a scrubbed environment (done by the parent), no network from
Python code (socket stubs, plus a network namespace when the host allows it) and
a parent that re-validates every byte of every reply.

Protocol. Parent -> child: ``{"id": int, "op": "embed", "texts": [str, ...]}`` or
``{"id": int, "op": "selfcheck"}``. Child -> parent, first a ready frame
``{"ready": true, "model_sha256": str, "dim": int}``, then one reply per request:
``{"id": int, "ok": true, "n": int, "dim": int, "truncated": int, "vectors": b64}``
or ``{"id": int, "ok": false, "code": str}``.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import struct
import sys

MAX_FRAME = 64 * 1024 * 1024
_PR_SET_PDEATHSIG = 1
_SIGKILL = 9


def _sandbox(mem: int, cpu_seconds: int) -> dict:
    """Best-effort limits and network cut. Returns what was achieved (for selfcheck)."""
    info = {"limits": False, "netns": False}
    # Python-level network block first: nothing below may open a socket.
    import socket

    def _refuse(*_a, **_k):
        raise OSError("network is disabled in this process")

    class _NoSocket:
        def __init__(self, *_a, **_k):
            raise OSError("network is disabled in this process")

    socket.socket = _NoSocket  # type: ignore[misc,assignment]
    socket.create_connection = _refuse  # type: ignore[assignment]
    socket.getaddrinfo = _refuse  # type: ignore[assignment]
    socket.gethostbyname = _refuse  # type: ignore[assignment]
    if not sys.platform.startswith("linux"):
        return info
    import ctypes
    import resource

    libc = ctypes.CDLL(None, use_errno=True)
    try:
        libc.prctl(_PR_SET_PDEATHSIG, _SIGKILL)
    except Exception:  # noqa: BLE001
        pass
    try:
        os.nice(10)
    except OSError:
        pass
    try:  # a network namespace without interfaces, when user namespaces are allowed
        info["netns"] = libc.unshare(0x40000000) == 0
    except Exception:  # noqa: BLE001
        pass
    if mem:
        resource.setrlimit(resource.RLIMIT_AS, (mem, mem))
    if cpu_seconds:
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds + 5))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    info["limits"] = True
    return info


def _read_exact(fh, n: int) -> bytes | None:
    buf = b""
    while len(buf) < n:
        chunk = fh.read(n - len(buf))
        if not chunk:
            return None
        buf += chunk
    return buf


def _read_frame(fh):
    head = _read_exact(fh, 4)
    if head is None:
        return None
    (size,) = struct.unpack(">I", head)
    if size > MAX_FRAME:
        raise ValueError("frame too large")
    body = _read_exact(fh, size)
    if body is None:
        return None
    return json.loads(body)


def _write_frame(fh, payload: dict) -> None:
    data = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8", "replace")
    fh.write(struct.pack(">I", len(data)) + data)
    fh.flush()


class FakeBackend:
    """Deterministic hashing bag of words: for tests (selected by a server setting only)."""

    dim = 32
    sha256 = "0" * 64

    def __init__(self, max_tokens: int) -> None:
        self.max_tokens = max_tokens

    def embed(self, texts):
        import numpy as np

        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        cut = 0
        for r, text in enumerate(texts):
            words = text.lower().split()
            if len(words) > self.max_tokens:
                cut += 1
                words = words[: self.max_tokens]
            for w in words:
                h = int.from_bytes(hashlib.md5(w.encode("utf-8", "replace")).digest()[:4], "big")
                out[r, h % self.dim] += 1.0
            if not out[r].any():
                out[r, 0] = 1.0
        return _unit(out), cut


def _unit(v):
    import numpy as np

    n = np.linalg.norm(v, axis=1, keepdims=True)
    return (v / np.maximum(n, 1e-12)).astype(np.float32)


class OnnxBackend:
    def __init__(self, a) -> None:
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer

        self._np = np
        manifest = json.load(open(a.manifest, encoding="utf-8"))
        blob = open(a.model, "rb").read()
        sha = hashlib.sha256(blob).hexdigest()
        if sha != manifest.get("sha256"):
            raise RuntimeError("model checksum mismatch")
        tok_bytes = open(a.tokenizer, "rb").read()
        if hashlib.sha256(tok_bytes).hexdigest() != manifest.get("tokenizer_sha256"):
            raise RuntimeError("tokenizer checksum mismatch")
        self.tok = Tokenizer.from_str(tok_bytes.decode("utf-8"))
        self.tok.enable_truncation(max_length=a.max_tokens)
        self.tok.enable_padding(pad_id=1, pad_token="<pad>")
        self.prefix = a.prefix
        self.max_tokens = a.max_tokens
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = a.threads
        opts.inter_op_num_threads = 1
        opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
        opts.enable_cpu_mem_arena = False
        opts.enable_mem_pattern = False
        self.sess = ort.InferenceSession(blob, sess_options=opts, providers=["CPUExecutionProvider"])
        del blob
        self._names = {i.name for i in self.sess.get_inputs()}
        self.sha256 = sha
        self.dim = int(manifest["dim"])

    def embed(self, texts):
        np = self._np
        enc = self.tok.encode_batch([self.prefix + t for t in texts])
        cut = sum(1 for e in enc if e.overflowing)
        ids = np.array([e.ids for e in enc], dtype=np.int64)
        mask = np.array([e.attention_mask for e in enc], dtype=np.int64)
        feeds = {"input_ids": ids, "attention_mask": mask}
        if "token_type_ids" in self._names:
            feeds["token_type_ids"] = np.zeros_like(ids)
        hidden = self.sess.run(None, feeds)[0]
        m = mask[..., None].astype(np.float32)
        pooled = (hidden * m).sum(1) / np.maximum(m.sum(1), 1.0)
        return _unit(pooled), cut


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--backend", choices=("onnx", "fake"), default="onnx")
    p.add_argument("--model")
    p.add_argument("--tokenizer")
    p.add_argument("--manifest")
    p.add_argument("--prefix", default="")
    p.add_argument("--threads", type=int, default=2)
    p.add_argument("--max-tokens", type=int, default=128)
    p.add_argument("--mem", type=int, default=0)
    p.add_argument("--cpu-seconds", type=int, default=0)
    a = p.parse_args()
    # Frames use the real stdout; stray prints from libraries go to stderr.
    out = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)
    inp = sys.stdin.buffer
    limits = _sandbox(a.mem, a.cpu_seconds)
    try:
        backend = FakeBackend(a.max_tokens) if a.backend == "fake" else OnnxBackend(a)
    except BaseException as exc:  # noqa: BLE001
        sys.stderr.write(f"embed child: model not loaded: {type(exc).__name__}: {exc}\n")
        _write_frame(out, {"ready": False, "code": "text_model_unavailable"})
        return 2
    _write_frame(out, {"ready": True, "model_sha256": backend.sha256, "dim": backend.dim})
    import numpy as np

    while True:
        try:
            req = _read_frame(inp)
        except (ValueError, OSError):
            return 3
        if req is None:
            return 0
        rid = req.get("id") if isinstance(req, dict) else None
        try:
            if req.get("op") == "selfcheck":
                import socket

                try:
                    socket.socket()
                    blocked = False
                except OSError:
                    blocked = True
                _write_frame(
                    out,
                    {"id": rid, "ok": True, "selfcheck": {"socket_blocked": blocked,
                     "env_keys": sorted(os.environ), "cwd": os.getcwd(), **limits}},
                )
                continue
            texts = req["texts"]
            if not isinstance(texts, list) or not all(isinstance(t, str) for t in texts):
                raise ValueError("texts")
            vecs, cut = backend.embed(texts)
            if vecs.shape != (len(texts), backend.dim) or not np.isfinite(vecs).all():
                raise ValueError("bad output")
            _write_frame(
                out,
                {"id": rid, "ok": True, "n": len(texts), "dim": backend.dim, "truncated": int(cut),
                 "vectors": base64.b64encode(np.ascontiguousarray(vecs, dtype="<f4").tobytes()).decode("ascii")},
            )
        except MemoryError:
            _write_frame(out, {"id": rid, "ok": False, "code": "text_embed_too_heavy"})
        except BaseException:  # noqa: BLE001
            import traceback

            traceback.print_exc(file=sys.stderr)
            _write_frame(out, {"id": rid, "ok": False, "code": "text_embed_failed"})


if __name__ == "__main__":
    sys.exit(main())
