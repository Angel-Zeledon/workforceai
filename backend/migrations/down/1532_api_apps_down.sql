-- Rollback of 1532_api_apps.sql: the apps of the public API, their keys, usage counters and the OAuth codes and tokens are
-- lost; every app key and every token of a person stops working at once. The legacy API tokens (711) are not touched.
DROP TABLE IF EXISTS api_oauth_tokens;
DROP TABLE IF EXISTS api_oauth_codes;
DROP TABLE IF EXISTS api_app_usage;
DROP TABLE IF EXISTS api_apps;
