-- Rollback of 1600_onprem_license.sql: the uploaded license file and the clock high-water mark are lost. An on-premise install
-- then shows "no license" (read-only) until the file is uploaded again or read from LICENSE_FILE; no business data is touched.
DROP TABLE IF EXISTS onprem_clock;
DROP TABLE IF EXISTS onprem_license;
