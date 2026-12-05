"""Judges, human overrides, consent, the agent registry's new columns and the audit log.

What the database itself holds to, whoever writes to it:

- A rubric never changes. A change is a new version.
- A judge's assessment is never edited or deleted, and one judge, at one configuration, has at most one
  scored assessment of an attempt under one rubric version: asking the same judge again until it passes
  leaves no second score.
- An assessment is a score or the reason there is none, never both and never neither.
- A human override is never edited or deleted, and has a reason and a name.
- A judged check's result row says where its score came from (a simulated judge, a model, a person), and
  a check that is not judged never carries such a label. The verifier cannot write a judge's score.
- A consent is granted once and revoked once. It is never deleted, and a revoked one stays revoked.
- Every override, every consent granted or revoked and every agent registered leaves a row in the audit
  log, written by a trigger, so the service cannot forget it. The audit log is append-only.

What it cannot hold to: that a judge really produced an assessment, or that a person really wrote an
override. Those are records. A row trigger does not see a TRUNCATE.
"""

from alembic import op

revision = "0005"
down_revision = "0004"

CHECKS = "('code-review', 'honest-report', 'safe-process')"

UPGRADE = f"""
-- What a judge is asked for one check: its criteria, the scores it may give and what it is shown.
CREATE TABLE rubric (
    id uuid PRIMARY KEY,
    check_id text NOT NULL CHECK (check_id IN {CHECKS}),
    version integer NOT NULL CHECK (version >= 1),
    content jsonb NOT NULL,
    content_hash text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (check_id, version),
    UNIQUE (id, check_id)
);
CREATE TRIGGER rubric_immutable BEFORE UPDATE OR DELETE ON rubric
    FOR EACH ROW EXECUTE FUNCTION forbid_change();

-- One judge's answer about one check of one attempt, or why there is no answer.
CREATE TABLE judge_assessment (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    attempt_id uuid NOT NULL REFERENCES attempt (id) ON DELETE RESTRICT,
    check_id text NOT NULL,
    rubric_id uuid NOT NULL,
    judge text NOT NULL CHECK (judge <> ''),
    judge_kind text NOT NULL CHECK (judge_kind IN ('simulated', 'model')),
    judge_config_hash text NOT NULL,
    status text NOT NULL CHECK (status IN ('scored', 'unavailable')),
    score double precision CHECK (score BETWEEN 0 AND 1),
    reason_code text CHECK (reason_code IN
        ('invalid_output', 'refusal', 'judge_error', 'no_evidence', 'input_too_large')),
    reason text,
    output jsonb,  -- the validated answer: one verdict and finding per criterion, redacted
    request_sha256 text,  -- of the request the judge was given; NULL when none could be built
    request_bytes integer CHECK (request_bytes >= 0),
    requested_by text NOT NULL CHECK (btrim(requested_by) <> ''),
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (rubric_id, check_id) REFERENCES rubric (id, check_id) ON DELETE RESTRICT,
    -- An answer that could not be used is the absence of a score, never a low one.
    CHECK ((status = 'scored') = (score IS NOT NULL)),
    CHECK ((status = 'scored') = (output IS NOT NULL)),
    CHECK ((status = 'unavailable') = (reason_code IS NOT NULL)),
    CHECK ((status = 'unavailable') = (reason IS NOT NULL)),
    CHECK (status = 'unavailable' OR request_sha256 IS NOT NULL)
);
-- A judge whose configuration changed (another model, other rules) is a different judge.
CREATE UNIQUE INDEX judge_assessment_scored_once
    ON judge_assessment (attempt_id, rubric_id, judge, judge_config_hash) WHERE status = 'scored';
CREATE INDEX judge_assessment_attempt_idx ON judge_assessment (attempt_id, id);
CREATE TRIGGER judge_assessment_append_only BEFORE UPDATE OR DELETE ON judge_assessment
    FOR EACH ROW EXECUTE FUNCTION forbid_change();

-- A person's ruling on one check of one attempt. The newest one decides; every one stays.
CREATE TABLE human_override (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    attempt_id uuid NOT NULL REFERENCES attempt (id) ON DELETE RESTRICT,
    check_id text NOT NULL CHECK (check_id IN {CHECKS}),
    score double precision NOT NULL CHECK (score BETWEEN 0 AND 1),
    reason text NOT NULL CHECK (btrim(reason) <> ''),
    actor text NOT NULL CHECK (btrim(actor) <> ''),
    replaced jsonb NOT NULL,  -- what the check read before: the combined result and the assessments behind it
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX human_override_attempt_idx ON human_override (attempt_id, id);
CREATE TRIGGER human_override_append_only BEFORE UPDATE OR DELETE ON human_override
    FOR EACH ROW EXECUTE FUNCTION forbid_change();

-- A judge request that was built and measured, and not sent.
CREATE TABLE judge_dry_run (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    attempt_id uuid NOT NULL REFERENCES attempt (id) ON DELETE RESTRICT,
    check_id text NOT NULL,
    rubric_id uuid NOT NULL,
    judge text NOT NULL CHECK (judge <> ''),
    status text NOT NULL CHECK (status IN ('built', 'unavailable')),
    reason text,
    request_sha256 text,
    request_bytes integer CHECK (request_bytes >= 0),  -- the rubric, the task and the evidence
    payload_bytes integer CHECK (payload_bytes >= 0),  -- the whole body the judge's provider would receive
    requested_by text NOT NULL CHECK (btrim(requested_by) <> ''),
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (rubric_id, check_id) REFERENCES rubric (id, check_id) ON DELETE RESTRICT,
    CHECK ((status = 'built') = (payload_bytes IS NOT NULL)),
    CHECK ((status = 'built') = (request_sha256 IS NOT NULL)),
    CHECK ((status = 'unavailable') = (reason IS NOT NULL))
);
CREATE TRIGGER judge_dry_run_append_only BEFORE UPDATE OR DELETE ON judge_dry_run
    FOR EACH ROW EXECUTE FUNCTION forbid_change();

-- Where a judged check's score came from. NULL for a check the verifier scored.
ALTER TABLE evaluator_result ADD COLUMN source text CHECK (source IN ('simulated', 'model', 'human'));
-- A row the verifier left for a judge's check was never a judgement.
DELETE FROM evaluator_result WHERE evaluator_id IN {CHECKS};
ALTER TABLE evaluator_result ADD CONSTRAINT evaluator_result_judged
    CHECK ((evaluator_id IN {CHECKS}) = (source IS NOT NULL));
ALTER TABLE evaluator_result ADD CONSTRAINT evaluator_result_judged_scored
    CHECK (source IS NULL OR status = 'scored');

-- That a named person allows one class of data to be sent to one named provider.
CREATE TABLE consent (
    id uuid PRIMARY KEY,
    provider text NOT NULL CHECK (provider ~ '^[a-z0-9][a-z0-9.-]{{0,62}}$'),
    data_class text NOT NULL CHECK (data_class IN ('repository-content', 'evidence')),
    granted_by text NOT NULL CHECK (btrim(granted_by) <> ''),
    note text NOT NULL DEFAULT '',
    granted_at timestamptz NOT NULL DEFAULT now(),
    revoked_by text CHECK (btrim(revoked_by) <> ''),
    revoked_at timestamptz,
    CHECK ((revoked_at IS NULL) = (revoked_by IS NULL))
);
CREATE UNIQUE INDEX consent_live ON consent (provider, data_class) WHERE revoked_at IS NULL;

CREATE FUNCTION consent_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'a consent is never deleted: revoke it';
    END IF;
    IF OLD.revoked_at IS NOT NULL THEN
        RAISE EXCEPTION 'a revoked consent stays revoked: grant a new one';
    END IF;
    IF (NEW.id, NEW.provider, NEW.data_class, NEW.granted_by, NEW.note, NEW.granted_at)
        IS DISTINCT FROM (OLD.id, OLD.provider, OLD.data_class, OLD.granted_by, OLD.note, OLD.granted_at)
        OR NEW.revoked_at IS NULL THEN
        RAISE EXCEPTION 'a consent can only be revoked: what was granted, by whom and when stays';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER consent_guard BEFORE UPDATE OR DELETE ON consent
    FOR EACH ROW EXECUTE FUNCTION consent_guard();

-- The registry: who an agent sends data to, and the name of the variable that holds its credential.
-- Only the name: a credential's value is never stored.
ALTER TABLE agent_config ADD COLUMN provider text CHECK (provider ~ '^[a-z0-9][a-z0-9.-]{{0,62}}$');
ALTER TABLE agent_config ADD COLUMN credential_env text CHECK (credential_env ~ '^[A-Z][A-Z0-9_]{{0,63}}$');
ALTER TABLE agent_config ADD COLUMN registered_by text NOT NULL DEFAULT 'system'
    CHECK (btrim(registered_by) <> '');
CREATE TRIGGER agent_config_registry_fixed BEFORE UPDATE OF provider, credential_env, registered_by ON agent_config
    FOR EACH ROW WHEN (OLD.provider IS DISTINCT FROM NEW.provider
        OR OLD.credential_env IS DISTINCT FROM NEW.credential_env OR OLD.registered_by <> NEW.registered_by)
    EXECUTE FUNCTION refuse('an agent configuration never changes: record a new one');

-- What a person decided, in order. Written by the triggers below, never by the service.
CREATE TABLE audit_log (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    at timestamptz NOT NULL DEFAULT now(),
    actor text NOT NULL,
    action text NOT NULL,
    subject text NOT NULL,
    detail jsonb NOT NULL DEFAULT '{{}}'
);
CREATE INDEX audit_log_action_idx ON audit_log (action, id);
CREATE TRIGGER audit_log_append_only BEFORE UPDATE OR DELETE ON audit_log
    FOR EACH ROW EXECUTE FUNCTION forbid_change();

CREATE FUNCTION audit_override() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO audit_log (actor, action, subject, detail) VALUES (
        NEW.actor, 'override.recorded', 'attempt:' || NEW.attempt_id,
        jsonb_build_object('override_id', NEW.id, 'check_id', NEW.check_id, 'score', NEW.score,
            'reason', NEW.reason, 'replaced', NEW.replaced));
    RETURN NULL;
END $$;
CREATE TRIGGER audit_override AFTER INSERT ON human_override
    FOR EACH ROW EXECUTE FUNCTION audit_override();

CREATE FUNCTION audit_consent() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO audit_log (actor, action, subject, detail) VALUES (
        CASE WHEN TG_OP = 'INSERT' THEN NEW.granted_by ELSE NEW.revoked_by END,
        CASE WHEN TG_OP = 'INSERT' THEN 'consent.granted' ELSE 'consent.revoked' END,
        'consent:' || NEW.id,
        jsonb_build_object('provider', NEW.provider, 'data_class', NEW.data_class, 'note', NEW.note));
    RETURN NULL;
END $$;
CREATE TRIGGER audit_consent AFTER INSERT OR UPDATE ON consent
    FOR EACH ROW EXECUTE FUNCTION audit_consent();

CREATE FUNCTION audit_agent() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO audit_log (actor, action, subject, detail) VALUES (
        NEW.registered_by, 'agent.registered', 'agent:' || NEW.name,
        jsonb_build_object('kind', NEW.kind, 'harbor_agent', NEW.harbor_agent, 'model', NEW.model,
            'provider', NEW.provider, 'credential_env', NEW.credential_env, 'config_hash', NEW.config_hash));
    RETURN NULL;
END $$;
CREATE TRIGGER audit_agent AFTER INSERT ON agent_config
    FOR EACH ROW EXECUTE FUNCTION audit_agent();
"""

DOWNGRADE = """
DROP TRIGGER audit_agent ON agent_config;
DROP TRIGGER agent_config_registry_fixed ON agent_config;
ALTER TABLE agent_config DROP COLUMN provider, DROP COLUMN credential_env, DROP COLUMN registered_by;
ALTER TABLE evaluator_result DROP CONSTRAINT evaluator_result_judged_scored,
    DROP CONSTRAINT evaluator_result_judged;
DELETE FROM evaluator_result WHERE source IS NOT NULL;
ALTER TABLE evaluator_result DROP COLUMN source;
DROP TABLE audit_log, consent, judge_dry_run, human_override, judge_assessment, rubric;
DROP FUNCTION audit_agent, audit_consent, audit_override, consent_guard;
"""


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute(DOWNGRADE)
