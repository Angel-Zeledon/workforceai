"""Actions after prediction: rules that send a message when something happens.

Built on the existing events (``webhooks.fire_event``, the scheduled-prediction
delivery): a rule says "when ``trigger`` happens on this deployment and the
result satisfies ``condition``, tell this destination".
"""
