"""The optimization loop: instruction bundles, sessions, candidates, the sealed held-out split, the ledger.

What the database itself holds to, whoever writes to it:

- An instruction bundle never changes, and its hash is the hash of its content.
- A run names the bundle it was given, and that never changes. An experiment's split never changes, and
  an experiment on one split holds attempts on that split's tasks only.
- A run that carries a bundle leaves the development split only as the one recorded held-out evaluation
  of a candidate that was accepted. Every such evaluation gets the next number of its session.
- A candidate moves only along its state machine, keeps its decision once it has one, is never deleted,
  spends no trial before a person approved it, and carries a decision whose verdict agrees with its state.
- A session's limits never change, and a session for an agent that can reach a model has a cost budget.
  An agent configuration never changes, so that cannot be undone by relabelling the agent.
- The champion history, the held-out evaluations and the ledger are append-only.

What it cannot hold to: that the gate really ran. A decision is a record. The database checks that the
record and the state agree, not where the record came from, and a row trigger does not see a TRUNCATE.
"""

from alembic import op

revision = "0004"
down_revision = "0003"

UPGRADE = """
CREATE FUNCTION refuse() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '%', TG_ARGV[0];
END $$;

-- The instruction file an agent run is given, at one content. A change is a new version.
CREATE TABLE instruction_bundle (
    id uuid PRIMARY KEY,
    name text NOT NULL CHECK (name ~ '^[a-z0-9][a-z0-9._-]{0,79}$'),
    version integer NOT NULL CHECK (version >= 1),
    content text NOT NULL CHECK (octet_length(content) BETWEEN 1 AND 65536),
    sha256 text NOT NULL,
    size_bytes integer NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (name, version),
    CHECK (size_bytes = octet_length(content)),
    CHECK (sha256 = encode(sha256(convert_to(content, 'UTF8')), 'hex'))
);
CREATE TRIGGER instruction_bundle_immutable BEFORE UPDATE OR DELETE ON instruction_bundle
    FOR EACH ROW EXECUTE FUNCTION forbid_change();

-- NULL: every task of the dataset version. Otherwise only the tasks of that split.
ALTER TABLE experiment ADD COLUMN split text CHECK (split IN ('development', 'held-out'));
CREATE TRIGGER experiment_split_fixed BEFORE UPDATE OF split, dataset_version_id ON experiment
    FOR EACH ROW WHEN (OLD.split IS DISTINCT FROM NEW.split OR OLD.dataset_version_id <> NEW.dataset_version_id)
    EXECUTE FUNCTION refuse('the split of an experiment cannot change, and neither can its dataset version');

-- How an agent runs is fixed once recorded: its kind, model and network need decide what a session owes.
CREATE TRIGGER agent_config_fixed BEFORE UPDATE ON agent_config
    FOR EACH ROW WHEN ((OLD.id, OLD.name, OLD.kind, OLD.harbor_agent, OLD.kwargs, OLD.needs_network, OLD.config_hash)
        IS DISTINCT FROM (NEW.id, NEW.name, NEW.kind, NEW.harbor_agent, NEW.kwargs, NEW.needs_network, NEW.config_hash)
        OR OLD.model IS DISTINCT FROM NEW.model)
    EXECUTE FUNCTION refuse('an agent configuration never changes: record a new one');

ALTER TABLE run ADD COLUMN instruction_bundle_id uuid REFERENCES instruction_bundle (id) ON DELETE RESTRICT;
CREATE TRIGGER run_bundle_fixed BEFORE UPDATE OF instruction_bundle_id, experiment_id ON run
    FOR EACH ROW WHEN (OLD.instruction_bundle_id IS DISTINCT FROM NEW.instruction_bundle_id
        OR OLD.experiment_id <> NEW.experiment_id)
    EXECUTE FUNCTION refuse('a run keeps the experiment and the instruction bundle it was created with');

CREATE FUNCTION attempt_split_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    wanted text;
    dataset uuid;
    actual text;
BEGIN
    SELECT e.split, e.dataset_version_id INTO wanted, dataset
        FROM run r JOIN experiment e ON e.id = r.experiment_id WHERE r.id = NEW.run_id;
    IF wanted IS NULL THEN
        RETURN NEW;
    END IF;
    SELECT split INTO actual FROM dataset_version_task
        WHERE dataset_version_id = dataset AND task_version_id = NEW.task_version_id;
    IF actual IS DISTINCT FROM wanted THEN
        RAISE EXCEPTION 'an experiment on the % split cannot hold an attempt on a task of another split', wanted;
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER attempt_split_guard BEFORE INSERT OR UPDATE OF run_id, task_version_id ON attempt
    FOR EACH ROW EXECUTE FUNCTION attempt_split_guard();

-- One loop that tries to improve one agent's instruction file on one frozen dataset version.
CREATE TABLE optimization_session (
    id uuid PRIMARY KEY,
    name text NOT NULL UNIQUE CHECK (name ~ '^[a-z0-9][a-z0-9._-]{0,59}$'),
    agent_config_id uuid NOT NULL REFERENCES agent_config (id) ON DELETE RESTRICT,
    dataset_version_id uuid NOT NULL REFERENCES dataset_version (id) ON DELETE RESTRICT,
    attempts_per_task integer NOT NULL CHECK (attempts_per_task BETWEEN 1 AND 10),
    max_iterations integer NOT NULL CHECK (max_iterations BETWEEN 1 AND 1000),
    attempt_budget integer NOT NULL CHECK (attempt_budget >= 1),
    cost_budget_usd numeric(14, 6) CHECK (cost_budget_usd > 0),  -- NULL: no cost budget
    champion_candidate_id uuid,
    created_by text NOT NULL CHECK (created_by <> ''),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE optimization_candidate (
    id uuid PRIMARY KEY,
    session_id uuid NOT NULL REFERENCES optimization_session (id) ON DELETE RESTRICT,
    seq integer NOT NULL CHECK (seq >= 0),  -- 0 is the baseline; the rest in the order they were proposed
    bundle_id uuid NOT NULL REFERENCES instruction_bundle (id) ON DELETE RESTRICT,
    source text NOT NULL CHECK (source <> ''),  -- 'baseline', or the proposer the file came from
    state text NOT NULL DEFAULT 'proposed' CHECK (state IN
        ('proposed', 'approved', 'evaluating', 'accepted', 'rejected', 'inconclusive', 'rolled_back')),
    note text NOT NULL DEFAULT '',
    proposed_by text NOT NULL CHECK (proposed_by <> ''),
    approved_by text CHECK (approved_by <> ''),
    approved_at timestamptz,
    parent_candidate_id uuid REFERENCES optimization_candidate (id) ON DELETE RESTRICT,
    dev_experiment_id uuid UNIQUE REFERENCES experiment (id) ON DELETE RESTRICT,
    decision jsonb,
    decided_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (session_id, seq),
    CHECK ((seq = 0) = (source = 'baseline')),
    -- No trial is spent on a candidate before a person approved it.
    CHECK (dev_experiment_id IS NULL OR approved_by IS NOT NULL),
    CHECK (state NOT IN ('approved', 'evaluating') OR approved_by IS NOT NULL),
    CHECK (state <> 'evaluating' OR dev_experiment_id IS NOT NULL),
    -- Whatever ended a candidate left its reasons, and the verdict recorded is the one its state shows.
    CHECK (state IN ('proposed', 'approved', 'evaluating') OR decision IS NOT NULL),
    -- COALESCE: a decision with no verdict at all must fail the check, and a NULL comparison would pass it.
    CHECK (state NOT IN ('accepted', 'rolled_back')
        OR COALESCE(decision->>'verdict', '') = (CASE WHEN seq = 0 THEN 'baseline' ELSE 'accept' END)),
    CHECK (state <> 'rejected' OR COALESCE(decision->>'verdict', '') = 'reject'),
    CHECK (state <> 'inconclusive' OR COALESCE(decision->>'verdict', '') = 'inconclusive')
);
ALTER TABLE optimization_session ADD FOREIGN KEY (champion_candidate_id)
    REFERENCES optimization_candidate (id) ON DELETE RESTRICT;

CREATE FUNCTION optimization_session_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'an optimization session is never deleted: its history is the record';
    END IF;
    IF TG_OP = 'INSERT' THEN
        -- Whatever the agent is labelled: one with a model or a network can spend money.
        IF NEW.cost_budget_usd IS NULL AND EXISTS (
            SELECT 1 FROM agent_config WHERE id = NEW.agent_config_id
                AND (kind = 'real' OR model IS NOT NULL OR needs_network)
        ) THEN
            RAISE EXCEPTION 'a session for an agent that can reach a model needs a cost budget';
        END IF;
        RETURN NEW;
    END IF;
    IF (NEW.id, NEW.name, NEW.agent_config_id, NEW.dataset_version_id, NEW.attempts_per_task,
        NEW.max_iterations, NEW.attempt_budget, NEW.created_by, NEW.created_at)
        IS DISTINCT FROM
       (OLD.id, OLD.name, OLD.agent_config_id, OLD.dataset_version_id, OLD.attempts_per_task,
        OLD.max_iterations, OLD.attempt_budget, OLD.created_by, OLD.created_at)
        OR NEW.cost_budget_usd IS DISTINCT FROM OLD.cost_budget_usd THEN
        RAISE EXCEPTION 'the limits of an optimization session cannot change: only its champion does';
    END IF;
    IF NEW.champion_candidate_id IS NULL OR NOT EXISTS (
        SELECT 1 FROM optimization_candidate
        WHERE id = NEW.champion_candidate_id AND session_id = NEW.id AND state = 'accepted'
    ) THEN
        RAISE EXCEPTION 'the champion of a session is one of its own accepted candidates';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER optimization_session_guard BEFORE INSERT OR UPDATE OR DELETE ON optimization_session
    FOR EACH ROW EXECUTE FUNCTION optimization_session_guard();

CREATE FUNCTION optimization_candidate_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'a candidate is never deleted: a rejected one stays readable with its reason';
    END IF;
    IF TG_OP = 'INSERT' THEN
        -- The baseline is the session's starting champion; everything else starts as a proposal.
        IF NEW.state <> (CASE WHEN NEW.seq = 0 THEN 'accepted' ELSE 'proposed' END) THEN
            RAISE EXCEPTION 'a candidate starts as proposed, and a baseline as accepted';
        END IF;
        RETURN NEW;
    END IF;
    IF (NEW.id, NEW.session_id, NEW.seq, NEW.bundle_id, NEW.source, NEW.proposed_by, NEW.created_at)
        IS DISTINCT FROM
       (OLD.id, OLD.session_id, OLD.seq, OLD.bundle_id, OLD.source, OLD.proposed_by, OLD.created_at) THEN
        RAISE EXCEPTION 'a candidate keeps its session, its number, its bundle and its source';
    END IF;
    IF OLD.decision IS NOT NULL AND NEW.decision IS DISTINCT FROM OLD.decision THEN
        RAISE EXCEPTION 'a recorded decision cannot change';
    END IF;
    IF OLD.dev_experiment_id IS NOT NULL AND NEW.dev_experiment_id IS DISTINCT FROM OLD.dev_experiment_id THEN
        RAISE EXCEPTION 'a candidate keeps the experiment it was evaluated in';
    END IF;
    IF NEW.state <> OLD.state AND NOT (
        (OLD.state = 'proposed' AND NEW.state IN ('approved', 'rejected'))
        OR (OLD.state = 'approved' AND NEW.state IN ('evaluating', 'rejected'))
        OR (OLD.state = 'evaluating' AND NEW.state IN ('accepted', 'rejected', 'inconclusive'))
        OR (OLD.state = 'accepted' AND NEW.state = 'rolled_back' AND OLD.seq > 0)
    ) THEN
        RAISE EXCEPTION 'a candidate cannot move from % to %', OLD.state, NEW.state;
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER optimization_candidate_guard BEFORE INSERT OR UPDATE OR DELETE ON optimization_candidate
    FOR EACH ROW EXECUTE FUNCTION optimization_candidate_guard();

-- Who was champion, in order. The last row of a session is its champion now.
CREATE TABLE champion_change (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    session_id uuid NOT NULL REFERENCES optimization_session (id) ON DELETE RESTRICT,
    candidate_id uuid NOT NULL REFERENCES optimization_candidate (id) ON DELETE RESTRICT,
    cause text NOT NULL CHECK (cause IN ('baseline', 'accepted', 'rollback')),
    actor text NOT NULL CHECK (actor <> ''),  -- 'gate', or the person who started the session or rolled back
    reason text NOT NULL DEFAULT '',
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TRIGGER champion_change_append_only BEFORE UPDATE OR DELETE ON champion_change
    FOR EACH ROW EXECUTE FUNCTION forbid_change();

-- Every time a session ran the held-out tasks. `look` is its number within the session: a result read
-- after the first is no longer independent of the choices made in between.
CREATE TABLE holdout_evaluation (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    session_id uuid NOT NULL REFERENCES optimization_session (id) ON DELETE RESTRICT,
    candidate_id uuid NOT NULL UNIQUE REFERENCES optimization_candidate (id) ON DELETE RESTRICT,
    experiment_id uuid NOT NULL UNIQUE REFERENCES experiment (id) ON DELETE RESTRICT,
    look integer NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (session_id, look)
);
CREATE FUNCTION holdout_evaluation_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    candidate optimization_candidate%ROWTYPE;
    held optimization_session%ROWTYPE;
    trial experiment%ROWTYPE;
BEGIN
    SELECT * INTO held FROM optimization_session WHERE id = NEW.session_id FOR NO KEY UPDATE;
    SELECT * INTO candidate FROM optimization_candidate WHERE id = NEW.candidate_id;
    SELECT * INTO trial FROM experiment WHERE id = NEW.experiment_id;
    IF candidate.session_id IS DISTINCT FROM NEW.session_id
        OR candidate.state IS DISTINCT FROM 'accepted' OR candidate.seq = 0 THEN
        RAISE EXCEPTION 'held-out tasks are sealed: they run only for a candidate of this session that the gate accepted';
    END IF;
    IF trial.split IS DISTINCT FROM 'held-out' OR trial.dataset_version_id IS DISTINCT FROM held.dataset_version_id THEN
        RAISE EXCEPTION 'a held-out evaluation is an experiment on the held-out split of the session''s dataset version';
    END IF;
    NEW.look := (SELECT count(*) FROM holdout_evaluation WHERE session_id = NEW.session_id) + 1;
    RETURN NEW;
END $$;
CREATE TRIGGER holdout_evaluation_guard BEFORE INSERT ON holdout_evaluation
    FOR EACH ROW EXECUTE FUNCTION holdout_evaluation_guard();
CREATE TRIGGER holdout_evaluation_append_only BEFORE UPDATE OR DELETE ON holdout_evaluation
    FOR EACH ROW EXECUTE FUNCTION forbid_change();

-- The seal. Checked when the transaction commits, so the run and the record of its held-out
-- evaluation can be written together, and neither can be written alone.
CREATE FUNCTION run_holdout_seal() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.instruction_bundle_id IS NULL
        OR (SELECT split FROM experiment WHERE id = NEW.experiment_id) IS NOT DISTINCT FROM 'development' THEN
        RETURN NULL;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM holdout_evaluation h JOIN optimization_candidate c ON c.id = h.candidate_id
        WHERE h.experiment_id = NEW.experiment_id AND c.bundle_id = NEW.instruction_bundle_id
    ) THEN
        RAISE EXCEPTION 'held-out tasks are sealed: a run that carries an instruction bundle leaves the development split only as the recorded evaluation of an accepted candidate';
    END IF;
    RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER run_holdout_seal AFTER INSERT ON run
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION run_holdout_seal();

-- What a session queued and what it turned out to cost. Budgets are read from here.
CREATE TABLE ledger_entry (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    session_id uuid NOT NULL REFERENCES optimization_session (id) ON DELETE RESTRICT,
    candidate_id uuid NOT NULL REFERENCES optimization_candidate (id) ON DELETE RESTRICT,
    experiment_id uuid NOT NULL REFERENCES experiment (id) ON DELETE RESTRICT,
    kind text NOT NULL CHECK (kind IN ('reserved', 'settled')),
    purpose text NOT NULL CHECK (purpose IN ('baseline', 'development', 'held-out')),
    attempts integer NOT NULL CHECK (attempts >= 0),  -- reserved: trials queued; settled: trials that ran
    cost_usd numeric(20, 6) CHECK (cost_usd >= 0),  -- settled: the recorded cost; NULL when none was recorded
    -- settled: trials that ran and whose cost is not fully known: none recorded, or tried more than once
    unrecorded integer CHECK (unrecorded >= 0),
    note text NOT NULL DEFAULT '',
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (experiment_id, kind),
    CHECK ((kind = 'settled') = (unrecorded IS NOT NULL)),
    CHECK (kind = 'settled' OR cost_usd IS NULL)
);
CREATE INDEX ledger_entry_session_idx ON ledger_entry (session_id, id);
CREATE TRIGGER ledger_entry_append_only BEFORE UPDATE OR DELETE ON ledger_entry
    FOR EACH ROW EXECUTE FUNCTION forbid_change();
"""

DOWNGRADE = """
DROP TRIGGER run_holdout_seal ON run;
DROP TRIGGER run_bundle_fixed ON run;
DROP TRIGGER attempt_split_guard ON attempt;
DROP TRIGGER experiment_split_fixed ON experiment;
DROP TRIGGER IF EXISTS agent_config_fixed ON agent_config;
ALTER TABLE optimization_session DROP COLUMN champion_candidate_id;
DROP TABLE ledger_entry, holdout_evaluation, champion_change, optimization_candidate, optimization_session;
ALTER TABLE run DROP COLUMN instruction_bundle_id;
ALTER TABLE experiment DROP COLUMN split;
DROP TABLE instruction_bundle;
DROP FUNCTION run_holdout_seal, holdout_evaluation_guard, optimization_candidate_guard,
    optimization_session_guard, attempt_split_guard, refuse;
"""


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute(DOWNGRADE)
