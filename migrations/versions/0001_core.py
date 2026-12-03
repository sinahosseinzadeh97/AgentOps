"""Core tables for the walking skeleton.

Written as SQL so the constraints that carry the guarantees are readable in one place:
immutable task versions, frozen dataset versions, one live job per attempt.
"""

from alembic import op

revision = "0001"
down_revision = None

UPGRADE = """
CREATE TABLE task_version (
    id uuid PRIMARY KEY,
    task_key text NOT NULL,
    digest text NOT NULL CHECK (digest ~ '^[0-9a-f]{64}$'),
    path text NOT NULL,
    evaluators jsonb NOT NULL,
    primary_evaluator text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (task_key, digest)
);

CREATE TABLE dataset_version (
    id uuid PRIMARY KEY,
    name text NOT NULL,
    version integer NOT NULL CHECK (version >= 1),
    state text NOT NULL DEFAULT 'draft' CHECK (state IN ('draft', 'frozen', 'retired')),
    integrity_hash text,
    created_at timestamptz NOT NULL DEFAULT now(),
    frozen_at timestamptz,
    UNIQUE (name, version),
    CHECK ((state = 'draft') = (integrity_hash IS NULL))
);

CREATE TABLE dataset_version_task (
    dataset_version_id uuid NOT NULL REFERENCES dataset_version (id) ON DELETE CASCADE,
    task_version_id uuid NOT NULL REFERENCES task_version (id) ON DELETE RESTRICT,
    split text NOT NULL DEFAULT 'development' CHECK (split IN ('development', 'held-out')),
    PRIMARY KEY (dataset_version_id, task_version_id)
);

CREATE TABLE agent_config (
    id uuid PRIMARY KEY,
    name text NOT NULL UNIQUE,
    kind text NOT NULL CHECK (kind IN ('reference', 'simulated', 'real')),
    harbor_agent text NOT NULL,
    model text,
    kwargs jsonb NOT NULL DEFAULT '{}',
    needs_network boolean NOT NULL DEFAULT false,
    config_hash text NOT NULL UNIQUE,
    verification text NOT NULL DEFAULT 'unverified' CHECK (verification IN ('verified', 'unverified')),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE experiment (
    id uuid PRIMARY KEY,
    name text NOT NULL UNIQUE,
    dataset_version_id uuid NOT NULL REFERENCES dataset_version (id) ON DELETE RESTRICT,
    attempts_per_task integer NOT NULL CHECK (attempts_per_task BETWEEN 1 AND 10),
    state text NOT NULL DEFAULT 'draft'
        CHECK (state IN ('draft', 'running', 'complete', 'partial', 'cancelled')),
    created_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    finished_at timestamptz
);

CREATE TABLE run (
    id uuid PRIMARY KEY,
    experiment_id uuid NOT NULL REFERENCES experiment (id) ON DELETE CASCADE,
    agent_config_id uuid NOT NULL REFERENCES agent_config (id) ON DELETE RESTRICT,
    UNIQUE (experiment_id, agent_config_id)
);

CREATE TABLE attempt (
    id uuid PRIMARY KEY,
    run_id uuid NOT NULL REFERENCES run (id) ON DELETE CASCADE,
    task_version_id uuid NOT NULL REFERENCES task_version (id) ON DELETE RESTRICT,
    attempt_no integer NOT NULL CHECK (attempt_no >= 1),
    state text NOT NULL DEFAULT 'pending'
        CHECK (state IN ('pending', 'running', 'finished', 'infra_failed', 'cancelled')),
    try_no integer NOT NULL DEFAULT 0,
    cancel_requested boolean NOT NULL DEFAULT false,
    network_enforcement text CHECK (network_enforcement IN ('none-overlay', 'harbor-policy', 'open')),
    exception_type text,
    trial_dir text,
    n_input_tokens bigint,
    n_cache_tokens bigint,
    n_output_tokens bigint,
    cost_usd numeric(12, 6),
    started_at timestamptz,
    finished_at timestamptz,
    UNIQUE (run_id, task_version_id, attempt_no)
);
CREATE INDEX attempt_run_idx ON attempt (run_id);

CREATE TABLE evaluator_result (
    attempt_id uuid NOT NULL REFERENCES attempt (id) ON DELETE CASCADE,
    evaluator_id text NOT NULL,
    score double precision,
    status text NOT NULL CHECK (status IN ('scored', 'missing')),
    PRIMARY KEY (attempt_id, evaluator_id),
    CHECK ((status = 'scored') = (score IS NOT NULL))
);

CREATE TABLE job (
    id uuid PRIMARY KEY,
    attempt_id uuid NOT NULL REFERENCES attempt (id) ON DELETE CASCADE,
    try_no integer NOT NULL,
    state text NOT NULL DEFAULT 'queued'
        CHECK (state IN ('queued', 'running', 'succeeded', 'failed', 'cancelled')),
    idempotency_key text NOT NULL UNIQUE,
    harbor_pid integer,
    created_at timestamptz NOT NULL DEFAULT now(),
    claimed_at timestamptz,
    finished_at timestamptz,
    error text
);
-- An attempt can never be queued or running twice at once.
CREATE UNIQUE INDEX job_one_live_per_attempt ON job (attempt_id) WHERE state IN ('queued', 'running');
CREATE INDEX job_queue_idx ON job (created_at) WHERE state = 'queued';

-- A task version is content-addressed: once recorded it never changes.
CREATE FUNCTION forbid_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% rows are immutable', TG_TABLE_NAME;
END $$;
CREATE TRIGGER task_version_immutable BEFORE UPDATE OR DELETE ON task_version
    FOR EACH ROW EXECUTE FUNCTION forbid_change();

-- Once a dataset version leaves draft it cannot be deleted, renamed, re-hashed, re-dated or
-- reopened. The only change left is frozen -> retired.
CREATE FUNCTION dataset_version_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.state = 'draft' THEN
        IF TG_OP = 'DELETE' THEN
            RETURN OLD;
        END IF;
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
CREATE TRIGGER dataset_version_guard BEFORE UPDATE OR DELETE ON dataset_version
    FOR EACH ROW EXECUTE FUNCTION dataset_version_guard();

-- Tasks can be added to, removed from or moved between dataset versions only while every
-- version involved is a draft. Both the old and the new parent are checked, so a task cannot
-- be moved out of a frozen version by re-pointing its row.
CREATE FUNCTION dataset_membership_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    old_parent uuid;
    new_parent uuid;
    locked_state text;
BEGIN
    IF TG_OP <> 'INSERT' THEN
        old_parent := OLD.dataset_version_id;
    END IF;
    IF TG_OP <> 'DELETE' THEN
        new_parent := NEW.dataset_version_id;
    END IF;
    SELECT state INTO locked_state FROM dataset_version
        WHERE id IN (old_parent, new_parent) AND state <> 'draft' LIMIT 1;
    IF locked_state IS NOT NULL THEN
        RAISE EXCEPTION 'dataset version is %, its tasks cannot change', locked_state;
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER dataset_membership_guard BEFORE INSERT OR UPDATE OR DELETE ON dataset_version_task
    FOR EACH ROW EXECUTE FUNCTION dataset_membership_guard();
"""

DOWNGRADE = """
DROP TABLE job, evaluator_result, attempt, run, experiment, agent_config,
    dataset_version_task, dataset_version, task_version CASCADE;
DROP FUNCTION forbid_change, dataset_version_guard, dataset_membership_guard;
"""


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute(DOWNGRADE)
