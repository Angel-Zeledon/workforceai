"""Uplift modelling: who does an action (a discount, a campaign) actually change?

``engine`` is numpy / sklearn only (T-learner and S-learner with 3-fold cross-fitting,
uplift and Qini curves, deciles, targeting list); the API module checks the
experiment first and refuses instead of guessing.
"""
