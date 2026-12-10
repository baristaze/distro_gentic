-- A validation session keeps the session whose work it validates, if one:
-- its check runs on that session's pin, its base and its side of its
-- tenant's wall. A session stored before this change names none, and runs
-- as it did: as a session of the cloud that pinned nothing.

ALTER TABLE core.validation_sessions ADD COLUMN work_of uuid NULL;
