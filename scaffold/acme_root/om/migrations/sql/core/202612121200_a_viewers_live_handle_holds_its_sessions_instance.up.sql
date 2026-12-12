-- A workspace's binding keeps when the last handle a viewer holds to the
-- port its kind declares lapses: the instance stays past its grace until
-- then. A binding stored before this change holds nothing past its grace.

ALTER TABLE core.agent_workspace_bindings ADD COLUMN held_until timestamptz NULL;
