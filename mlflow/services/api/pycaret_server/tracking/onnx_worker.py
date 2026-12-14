"""Child process that loads and runs ONE user-registered ONNX model.

Started by ``onnx_sandbox`` as a plain script (``python -I onnx_worker.py <model file>``): it
imports nothing of the server, runs with memory and CPU limits set by the parent, and speaks
JSON lines on stdin / stdout. Kept free of imports from ``pycaret_server`` on purpose.
"""

from __future__ import annotations

import json
import sys

_NP = {
    "tensor(float)": "float32",
    "tensor(double)": "float64",
    "tensor(int64)": "int64",
    "tensor(int32)": "int32",
    "tensor(bool)": "bool",
    "tensor(string)": "object",
}


def _send(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def _dump(value):  # noqa: ANN001, ANN202
    import numpy as np

    if isinstance(value, list) and value and isinstance(value[0], dict):
        return {"kind": "maps", "data": [[[k, float(v)] for k, v in row.items()] for row in value]}
    arr = np.asarray(value)
    return {"kind": "array", "data": arr.tolist()}


def main() -> None:
    import numpy as np
    import onnxruntime as ort

    with open(sys.argv[1], "rb") as fh:
        data = fh.read()
    so = ort.SessionOptions()
    so.intra_op_num_threads = 1
    so.inter_op_num_threads = 1
    so.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    so.enable_cpu_mem_arena = False
    so.enable_mem_pattern = False
    so.log_severity_level = 3
    so.add_session_config_entry("session.intra_op.allow_spinning", "0")
    sess = ort.InferenceSession(data, sess_options=so, providers=["CPUExecutionProvider"])
    del data
    _send(
        {
            "ok": True,
            "inputs": [
                {
                    "name": i.name,
                    "type": i.type,
                    "shape": [d if isinstance(d, int) else None for d in (i.shape or [])],
                }
                for i in sess.get_inputs()
            ],
            "outputs": [{"name": o.name, "type": o.type} for o in sess.get_outputs()],
        }
    )
    types = {i.name: i.type for i in sess.get_inputs()}
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
            feed = {}
            for name, spec in req["feed"].items():
                dtype = _NP.get(types[name], "float32")
                arr = np.array(spec["data"], dtype=dtype if dtype != "object" else object)
                feed[name] = arr.reshape(spec["shape"])
            outs = sess.run(None, feed)
            _send({"ok": True, "outputs": [_dump(o) for o in outs]})
        except MemoryError:
            _send({"ok": False, "error": "the model needs more memory than allowed"})
        except Exception as exc:  # noqa: BLE001 - reported to the parent, which stays alive
            _send({"ok": False, "error": str(exc)[:300]})


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001
        try:
            _send({"ok": False, "error": str(exc)[:300]})
        except Exception:  # noqa: BLE001
            pass
        sys.exit(1)
