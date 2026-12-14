# Task leaderlock (feat/studio-v2-leaderlock) - PAUSED by coordinator

Status: code committed, tests NOT RUN (run leaderlock-py1 killed by PID on coordinator stop; no pytest totals).
Built: services/api/pycaret_server/leader.py (Redis SET NX PX + Lua renew/compare-delete release; DB lease; memory fake), scheduler_lock.py delegates to it, every APScheduler job gated (scheduler.py _LeaderGatedScheduler; serving_tick exempt as replica-local), 2s tick-claim slots.
Migration b3d5f7a9c1e2 (down_revision a8c2e4f6b1d3): epoch fencing column on existing scheduler_leases (table already existed). Env: PYCARET_LEADER_REDIS_URL, PYCARET_SCHEDULER_LEASE_RENEW_SECONDS (existing LEASE_SECONDS, LEADER_LOCK). No new deps; no new API errors.
Not done: test run (tests/test_leader_lock.py, test_public_api.py, test_error_codes.py), real-Redis test, other in-process loops (agents/serving supervisors) not reviewed.
