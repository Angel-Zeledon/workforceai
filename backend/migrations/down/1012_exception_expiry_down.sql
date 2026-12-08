-- Down of 1012_exception_expiry.sql: exceptions stop expiring and stop needing an independent acceptance (the expiry date, the
-- status and who proposed or accepted are removed from every exception). Exceptions that were only proposed, or already expired, are
-- dropped (they must not come back to life as permanent ones); the leader can ask again.
UPDATE org_settings os
SET rules = jsonb_set(os.rules, '{permissions,agents}', (
        SELECT COALESCE(jsonb_object_agg(a.key,
            CASE WHEN jsonb_typeof(a.value -> 'exceptions') = 'array' THEN
                jsonb_set(a.value, '{exceptions}', (
                    SELECT COALESCE(jsonb_agg(e - 'expires_at' - 'status' - 'proposed_by' - 'accepted_by' - 'accepted_at' - 'renew_requested_by' ORDER BY ord), '[]'::jsonb)
                    FROM jsonb_array_elements(a.value -> 'exceptions') WITH ORDINALITY AS t(e, ord)
                    WHERE COALESCE(e ->> 'status', '') <> 'proposed' AND (NOT (e ? 'expires_at') OR (e ->> 'expires_at')::timestamptz > now())))
            ELSE a.value END), '{}'::jsonb)
        FROM jsonb_each(os.rules #> '{permissions,agents}') AS a))
WHERE jsonb_typeof(os.rules #> '{permissions,agents}') = 'object';
