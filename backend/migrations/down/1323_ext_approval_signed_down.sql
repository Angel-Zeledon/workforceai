-- Down of 1323_ext_approval_signed.sql: the signing secret and the ledger of external decisions are lost (the public API
-- decides with the token alone again).
DROP TABLE IF EXISTS ext_approval_decisions;
DROP TABLE IF EXISTS ext_approval_signing;
