"""What each phase of a trial was launched under, and the version of the agent's tool that ran.

Both are new columns on `attempt`, and both are NULL on every attempt recorded before them. For those
the record does not say: `network_enforcement = 'harbor-policy'` then meant Harbor's policy in the
agent's phase only, with setup and the verifier on an open network (spikes/host_api_reach.sh), and the
tool's version was written nowhere but Harbor's own result file. A NULL is "not recorded", never a
guess at either.

The pinned version itself needs no column: it is `kwargs.version` of the agent's configuration, which
is part of the configuration's hash and never changes.
"""

from alembic import op

revision = "0006"
down_revision = "0005"

# One phase: its policy, the hosts opened beside it, and whether Harbor was left to open the model's host.
# A host is a plain name: an allow-list of `*` or of an address range would be an open phase by another
# name. No interface means no hosts. IS TRUE: a missing key makes the test NULL, and a CHECK lets NULL through.
PHASE = """((jsonb_typeof({0}) = 'object'
        AND {0} ->> 'policy' IN ('none', 'no-network')
        AND jsonb_typeof({0} -> 'hosts') = 'array'
        AND NOT jsonb_path_exists({0} -> 'hosts', '$[*] ? (@.type() != "string")')
        AND NOT jsonb_path_exists({0} -> 'hosts', '$[*] ? (@ == "" || @ like_regex "[^a-z0-9.-]")')
        AND ({0} ->> 'policy' = 'no-network' OR {0} -> 'hosts' = '[]'::jsonb)
        AND jsonb_typeof({0} -> 'model_host') = 'boolean') IS TRUE)"""
SETUP, AGENT, VERIFIER = (
    "(network_phases -> 'setup')",
    "(network_phases -> 'agent')",
    "(network_phases -> 'verifier')",
)
UPGRADE = f"""
ALTER TABLE attempt
    ADD COLUMN network_phases jsonb,
    ADD COLUMN agent_version text CHECK (agent_version <> ''),
    -- Setup, the agent and the verifier. No phase can be recorded as open: the worker launches none that
    -- way. Harbor opens a model's host in the agent's phase only, and only under its own policy.
    ADD CONSTRAINT attempt_network_phases_shape CHECK (network_phases IS NULL OR (
        {PHASE.format(SETUP)}
        AND {PHASE.format(AGENT)}
        AND {PHASE.format(VERIFIER)}
        AND NOT ({SETUP} -> 'model_host')::boolean
        AND NOT ({VERIFIER} -> 'model_host')::boolean
        AND NOT (({AGENT} -> 'model_host')::boolean AND {AGENT} ->> 'policy' = 'none'))),
    -- A trial that was launched says how; one that was not says nothing.
    ADD CONSTRAINT attempt_network_phases_launched
        CHECK (network_phases IS NULL OR network_enforcement IS NOT NULL),
    -- The record and the mechanism agree: no interface in every phase under the overlay, Harbor's policy
    -- in every phase otherwise.
    ADD CONSTRAINT attempt_network_phases_mechanism CHECK (network_phases IS NULL OR (
        {SETUP} ->> 'policy' = {AGENT} ->> 'policy'
        AND {AGENT} ->> 'policy' = {VERIFIER} ->> 'policy'
        AND ({AGENT} ->> 'policy' = 'none') = (network_enforcement = 'none-overlay')));
"""
DOWNGRADE = """
ALTER TABLE attempt
    DROP CONSTRAINT attempt_network_phases_mechanism,
    DROP CONSTRAINT attempt_network_phases_launched,
    DROP CONSTRAINT attempt_network_phases_shape,
    DROP COLUMN agent_version,
    DROP COLUMN network_phases;
"""


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute(DOWNGRADE)
