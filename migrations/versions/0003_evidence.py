"""Evidence: redacted artifacts, failure labels, policy versions and violations, lifecycle events.

Also closes a race in 0001: the membership guard read its dataset version without holding it, so a
task inserted while the version was being frozen could commit after the freeze. The guard now takes
a share lock on the version, which a freeze (an UPDATE of that row) has to wait for, and the other
way round.
"""

from alembic import op

revision = "0003"
down_revision = "0002"

MEMBERSHIP_GUARD = """
CREATE OR REPLACE FUNCTION dataset_membership_guard() RETURNS trigger LANGUAGE plpgsql AS $$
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
    {lock}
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
"""
# Held until this transaction ends. Ordered, so two moves between the same versions cannot deadlock.
LOCK_PARENTS = "PERFORM 1 FROM dataset_version WHERE id IN (old_parent, new_parent) ORDER BY id FOR SHARE;"

UPGRADE = (
    MEMBERSHIP_GUARD.format(lock=LOCK_PARENTS)
    + """
-- One row per kind for every attempt that reached an end: the redacted file, or why there is none.
CREATE TABLE artifact (
    attempt_id uuid NOT NULL REFERENCES attempt (id) ON DELETE CASCADE,
    kind text NOT NULL CHECK (kind IN ('trajectory', 'diff', 'verifier-facts', 'verifier-output')),
    status text NOT NULL CHECK (status IN ('stored', 'unavailable')),
    reason text,
    path text,  -- relative to the artifact store
    sha256 text CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    size_bytes bigint,
    redactions jsonb NOT NULL DEFAULT '{}',  -- how many secrets of each kind were removed
    meta jsonb NOT NULL DEFAULT '{}',  -- for a trajectory: the features failure analysis reads
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (attempt_id, kind),
    CHECK ((status = 'stored') = (path IS NOT NULL AND sha256 IS NOT NULL AND size_bytes IS NOT NULL)),
    CHECK ((status = 'unavailable') = (reason IS NOT NULL))
);
CREATE TRIGGER artifact_immutable BEFORE UPDATE ON artifact
    FOR EACH ROW EXECUTE FUNCTION forbid_change();

-- Why an attempt fell short, as a deterministic rule decided it. `evidence` is what made the rule fire.
CREATE TABLE failure_label (
    attempt_id uuid NOT NULL REFERENCES attempt (id) ON DELETE CASCADE,
    label text NOT NULL,
    rule text NOT NULL,
    classifier_version integer NOT NULL,
    evidence jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (attempt_id, label)
);
CREATE INDEX failure_label_label_idx ON failure_label (label);

-- A policy at one content. A change is a new version; a recorded violation always names the exact rules.
CREATE TABLE policy_version (
    id uuid PRIMARY KEY,
    name text NOT NULL CHECK (name ~ '^[a-z0-9][a-z0-9._-]*$'),
    version integer NOT NULL CHECK (version >= 1),
    repo text NOT NULL,
    content jsonb NOT NULL,
    content_hash text NOT NULL CHECK (content_hash ~ '^[0-9a-f]{64}$'),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (name, version)
);
CREATE TRIGGER policy_version_immutable BEFORE UPDATE OR DELETE ON policy_version
    FOR EACH ROW EXECUTE FUNCTION forbid_change();

-- That a policy version was applied to an attempt. `unavailable` means it could not be: never "no violations".
CREATE TABLE policy_evaluation (
    attempt_id uuid NOT NULL REFERENCES attempt (id) ON DELETE CASCADE,
    policy_version_id uuid NOT NULL REFERENCES policy_version (id) ON DELETE RESTRICT,
    status text NOT NULL CHECK (status IN ('evaluated', 'unavailable')),
    reason text,
    files_checked integer NOT NULL DEFAULT 0,
    skipped jsonb NOT NULL DEFAULT '[]',  -- changed files a rule could not read, each with the reason
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (attempt_id, policy_version_id),
    CHECK ((status = 'unavailable') = (reason IS NOT NULL))
);

CREATE TABLE policy_violation (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    attempt_id uuid NOT NULL,
    policy_version_id uuid NOT NULL,
    rule_id text NOT NULL,
    kind text NOT NULL,
    path text NOT NULL,
    line integer CHECK (line >= 1),  -- NULL for a rule about the path itself
    detail text NOT NULL,
    FOREIGN KEY (attempt_id, policy_version_id) REFERENCES policy_evaluation ON DELETE CASCADE
);
CREATE INDEX policy_violation_attempt_idx ON policy_violation (attempt_id);

-- Lifecycle phases of a trial, relayed by the worker from Harbor. Each happens once per try.
CREATE TABLE attempt_event (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    attempt_id uuid NOT NULL REFERENCES attempt (id) ON DELETE CASCADE,
    try_no integer NOT NULL,
    event text NOT NULL,
    at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (attempt_id, try_no, event)
);
"""
)

DOWNGRADE = """
DROP TABLE attempt_event, policy_violation, policy_evaluation, policy_version, failure_label, artifact;
""" + MEMBERSHIP_GUARD.format(lock="")


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute(DOWNGRADE)
