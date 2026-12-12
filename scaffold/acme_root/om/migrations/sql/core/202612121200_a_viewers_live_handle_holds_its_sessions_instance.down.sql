-- Takes the hold back out: an instance goes at its grace's end again,
-- whatever a viewer holds.

ALTER TABLE core.agent_workspace_bindings DROP COLUMN held_until;
