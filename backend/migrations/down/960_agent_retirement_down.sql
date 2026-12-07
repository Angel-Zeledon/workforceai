-- Bring every retired agent back (their state would otherwise stay hidden forever), then drop the records.
UPDATE agents SET state = 'idle', activity = 'Disponible' WHERE state = 'retired';
DROP TABLE IF EXISTS agent_retirements;
