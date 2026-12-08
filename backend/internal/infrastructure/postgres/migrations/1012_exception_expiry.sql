-- Permission exceptions that raise autonomy ("Aprobar y no volver a preguntar", "Nunca preguntar", "Preguntar solo si...") now
-- EXPIRE (90 days by default, configurable per organization) and must be accepted by someone who is not the agent's
-- responsible. The exceptions live in org_settings.rules.permissions.agents.<agent>.exceptions[]; every one that exists today
-- and is not "always ask" ends 90 days from now (status active, as accepted when it was created). Idempotent: an exception
-- that already has expires_at is left alone; "ask" exceptions never expire.
-- Down: backend/migrations/down/1012_exception_expiry_down.sql.

UPDATE org_settings os
SET rules = jsonb_set(os.rules, '{permissions,agents}', (
        SELECT COALESCE(jsonb_object_agg(a.key,
            CASE WHEN jsonb_typeof(a.value -> 'exceptions') = 'array' THEN
                jsonb_set(a.value, '{exceptions}', (
                    SELECT COALESCE(jsonb_agg(
                        CASE WHEN e ->> 'mode' <> 'ask' AND NOT (e ? 'expires_at') THEN
                            e || jsonb_build_object(
                                'expires_at', to_char((now() + interval '90 days') AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"'),
                                'status', 'active')
                        ELSE e END
                        ORDER BY ord), '[]'::jsonb)
                    FROM jsonb_array_elements(a.value -> 'exceptions') WITH ORDINALITY AS t(e, ord)))
            ELSE a.value END), '{}'::jsonb)
        FROM jsonb_each(os.rules #> '{permissions,agents}') AS a))
WHERE jsonb_typeof(os.rules #> '{permissions,agents}') = 'object';
