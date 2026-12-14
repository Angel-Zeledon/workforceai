"""The ONNX sandbox: the only place a user-supplied ONNX file is parsed, checked or run.

``service`` is the internal HTTP service (own container, no secrets, no ``/data``),
``child`` the throw-away process that does the work for one request, and ``client``
what the API uses to talk to it.
"""
