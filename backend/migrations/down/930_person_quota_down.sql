-- Rollback of 930_person_quota.sql: the quotas per person and their requests are lost.
DROP TABLE IF EXISTS person_quota_requests;
DROP TABLE IF EXISTS person_quota_extras;
DROP TABLE IF EXISTS person_quotas;
DROP TABLE IF EXISTS person_quota_config;
