-- Down of 1320_rollout_waves.sql: the waves, the checklists and the go / no-go record are lost (the departments are open again).
DROP TABLE IF EXISTS rollout_decisions;
DROP TABLE IF EXISTS rollout_readiness;
DROP TABLE IF EXISTS rollout_depts;
DROP TABLE IF EXISTS rollout_waves;
