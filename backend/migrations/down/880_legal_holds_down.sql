DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['messages', 'conversations', 'memories', 'memory_docs', 'requests', 'tasks', 'approvals', 'reports', 'agent_traces']
    LOOP
        IF to_regclass(t) IS NOT NULL THEN
            EXECUTE format('DROP TRIGGER IF EXISTS legal_hold_guard ON %I', t);
        END IF;
    END LOOP;
END
$$;
DROP FUNCTION IF EXISTS legal_hold_guard();
DROP TABLE IF EXISTS compliance_delegates;
DROP TABLE IF EXISTS legal_holds;
