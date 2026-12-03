"""Repositories, their profiles, and the validation evidence a dataset must have before it freezes.

The new guarantee is carried by the database, not by the callers: a draft dataset version
cannot become frozen unless every task in it has a passing `check` and a passing `controls`
validation recorded for exactly its current content digest.
"""

from alembic import op

revision = "0002"
down_revision = "0001"

GUARD_HEAD = """
CREATE OR REPLACE FUNCTION dataset_version_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.state = 'draft' THEN
        IF TG_OP = 'DELETE' THEN
            RETURN OLD;
        END IF;
"""
GUARD_TAIL = """
        RETURN NEW;
    END IF;
    IF TG_OP = 'DELETE'
        OR NEW.integrity_hash IS DISTINCT FROM OLD.integrity_hash
        OR NEW.frozen_at IS DISTINCT FROM OLD.frozen_at
        OR NEW.name <> OLD.name
        OR NEW.version <> OLD.version
        OR NOT (NEW.state = OLD.state OR (OLD.state = 'frozen' AND NEW.state = 'retired'))
    THEN
        RAISE EXCEPTION 'dataset version % v% is % and cannot be changed', OLD.name, OLD.version, OLD.state;
    END IF;
    RETURN NEW;
END $$;
"""
FREEZE_GATE = """
        IF NEW.state = 'frozen' AND EXISTS (SELECT 1 FROM unvalidated_tasks(OLD.id)) THEN
            RAISE EXCEPTION 'dataset version % v% cannot be frozen; no passing validation of the current content of: %',
                OLD.name, OLD.version, (SELECT string_agg(missing, ', ') FROM unvalidated_tasks(OLD.id) AS missing);
        END IF;
"""

UPGRADE = (
    """
CREATE TABLE repository (
    id uuid PRIMARY KEY,
    name text NOT NULL UNIQUE CHECK (name ~ '^[a-z0-9][a-z0-9._-]*$'),
    source_kind text NOT NULL CHECK (source_kind IN ('local', 'github')),
    source text NOT NULL,
    store_path text NOT NULL,
    head_commit text CHECK (head_commit ~ '^[0-9a-f]{40}$'),  -- NULL: the repository has no commit
    default_branch text,
    imported_at timestamptz NOT NULL DEFAULT now()
);

-- A profile is a fact about one commit as one profiler version read it. It never changes.
CREATE TABLE repo_profile (
    repository_id uuid NOT NULL REFERENCES repository (id) ON DELETE CASCADE,
    commit_id text NOT NULL CHECK (commit_id ~ '^[0-9a-f]{40}$'),
    profiler_version integer NOT NULL,
    profile jsonb NOT NULL,
    fix_candidates jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (repository_id, commit_id, profiler_version)
);
CREATE TRIGGER repo_profile_immutable BEFORE UPDATE ON repo_profile
    FOR EACH ROW EXECUTE FUNCTION forbid_change();

-- Validation evidence is appended and never edited. For one task content and one kind,
-- the newest row is the verdict, so a later failure overrides an earlier pass.
CREATE TABLE task_validation (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    task_key text NOT NULL,
    digest text NOT NULL CHECK (digest ~ '^[0-9a-f]{64}$'),
    kind text NOT NULL CHECK (kind IN ('check', 'controls')),
    ok boolean NOT NULL,
    report jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX task_validation_latest ON task_validation (task_key, digest, kind, id DESC);
CREATE TRIGGER task_validation_immutable BEFORE UPDATE OR DELETE ON task_validation
    FOR EACH ROW EXECUTE FUNCTION forbid_change();

-- What the task says about itself (category, split, commits), copied at import for listing.
ALTER TABLE task_version ADD COLUMN meta jsonb NOT NULL DEFAULT '{}';

-- Tasks of a dataset version that lack a passing validation of their current digest, as "key (kind)".
CREATE FUNCTION unvalidated_tasks(version_id uuid) RETURNS SETOF text LANGUAGE sql STABLE AS $$
    SELECT tv.task_key || ' (' || k.kind || ')'
    FROM dataset_version_task m
    JOIN task_version tv ON tv.id = m.task_version_id
    CROSS JOIN (VALUES ('check'), ('controls')) AS k (kind)
    WHERE m.dataset_version_id = version_id
      AND NOT COALESCE((
          SELECT v.ok FROM task_validation v
          WHERE v.task_key = tv.task_key AND v.digest = tv.digest AND v.kind = k.kind
          ORDER BY v.id DESC LIMIT 1
      ), false)
    ORDER BY 1
$$;
"""
    + GUARD_HEAD
    + FREEZE_GATE
    + GUARD_TAIL
)

DOWNGRADE = (
    GUARD_HEAD
    + GUARD_TAIL
    + """
DROP FUNCTION unvalidated_tasks;
ALTER TABLE task_version DROP COLUMN meta;
DROP TABLE task_validation, repo_profile, repository;
"""
)


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute(DOWNGRADE)
