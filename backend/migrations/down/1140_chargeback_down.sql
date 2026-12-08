-- Down of 1140_chargeback.sql: the cost-centre codes, the allocation rule, the frozen periods and their log are lost.
DROP TABLE IF EXISTS chargeback_log;
DROP TABLE IF EXISTS chargeback_periods;
DROP TABLE IF EXISTS chargeback_settings;
DROP TABLE IF EXISTS chargeback_centres;
