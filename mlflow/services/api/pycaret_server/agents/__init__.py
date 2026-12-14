"""Compute agents: bring-your-own compute (see docs/studio-v2/design-computeagent.md).

* ``auth``        agent tokens and the dependency that resolves them
* ``signing``     HMAC-signed, short-lived data / upload URLs
* ``trust``       the artifact safety policy (the server never loads agent pickles)
* ``onnx_check``  isolated verification of an ONNX graph an agent uploaded
* ``service``     claim, heartbeat, events, finish, requeue / fail sweeps
* ``runner``      the training of one job (runs on the agent's machine)
* ``client``      the agent loop (``pycaret-server agent``)
"""
