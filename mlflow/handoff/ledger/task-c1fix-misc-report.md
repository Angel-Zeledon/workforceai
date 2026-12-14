# c1fix-misc report

Failing tests (c1): test_connections_new_kinds_api (2), test_klaviyo_holded (1), test_integrations_units (1), test_integrations_s3_moto (1). All were stale tests; product code was right.
- klaviyo push preview: `fields` now includes `reasons` (reason codes) -> test expects `reasons: None`.
- s3 registrable: driver registry now has the object-storage driver -> test accepts s3.
- connection test response now carries `warnings` -> test expects `warnings: []`.
- `classify` renamed `classify_connect_error` -> s3 moto test updated.
- `limited_select` only wraps; read-only rejection is `validate_readonly_query` -> databricks test updated.
Other failing files in c1-api logs all belong to other agents' lists (hpo, dltrain, notebook_*, tracking*, etc.); none left unowned.
Scale branch: cherry-picked b9c2c5326 and 4197b8c4b (after merge 461a44e7e; int21 lacked both; conflict in tests/_error_codes.py resolved by keeping both blocks).
Final run: c1fix-misc-1: 105 passed, EXIT 0 (the 4 files + test_scale_core). Label c1fix-misc-2 is a redundant re-run (first launch collided with a duplicate container).
Left: nothing.
