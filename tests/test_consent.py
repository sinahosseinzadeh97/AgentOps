"""Consent to a data flow, the spend gate, the agent registry and credentials by name (M6)."""

import os
import tomllib
import uuid
from pathlib import Path

import planted
import pytest
from conftest import TEST_PROVIDER
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session
from trials import running_job

from agenteval import consent
from agenteval.agents import add_agent, config_hash, register_agent
from agenteval.config import get_settings
from agenteval.experiments import ExperimentError, create_experiment, start_experiment
from agenteval.harbor import HarborRunner, TrialSpec
from agenteval.judge_request import EVIDENCE, REPOSITORY_CONTENT
from agenteval.models import AgentConfig, Attempt, AuditEntry, Consent, DatasetVersion, Job
from agenteval.queue import claim
from agenteval.tasks import dir_digest
from agenteval.worker import build_spec, launch_problem, restricted_task, under_policy

Agents = dict[str, AgentConfig]
CREDENTIAL = "AES_TEST_PROVIDER_API_KEY"


def refused(act: object) -> ExperimentError:
    with pytest.raises(ExperimentError) as caught:
        act()  # type: ignore[operator]
    return caught.value


def model_agent(session: Session, name: str = "codex-pilot", provider: str = TEST_PROVIDER) -> AgentConfig:
    return register_agent(
        session, name=name, harbor_agent="codex", model="some-model", provider=provider,
        credential_env=CREDENTIAL, registered_by="sina",
    )  # fmt: skip


# --- consent ----------------------------------------------------------------------------------------------


def test_a_consent_is_recorded_explicit_and_revocable(session: Session) -> None:
    assert consent.live(session, "anthropic", EVIDENCE) is None

    granted = consent.grant(session, "anthropic", EVIDENCE, "sina", "for the judge pilot")
    session.commit()

    assert consent.live(session, "anthropic", EVIDENCE).id == granted.id
    assert consent.live(session, "anthropic", REPOSITORY_CONTENT) is None  # one class is not the other
    assert consent.live(session, "openai", EVIDENCE) is None  # one provider is not the other
    assert refused(lambda: consent.grant(session, "anthropic", EVIDENCE, "sina")).code == "already_granted"

    revoked = consent.revoke(session, granted.id, "sina")
    session.commit()

    assert revoked.revoked_by == "sina" and revoked.revoked_at is not None
    assert consent.live(session, "anthropic", EVIDENCE) is None
    assert refused(lambda: consent.revoke(session, granted.id, "sina")).code == "already_revoked"
    assert refused(lambda: consent.revoke(session, uuid.uuid4(), "sina")).code == "not_found"
    again = consent.grant(session, "anthropic", EVIDENCE, "sina")  # allowed again only by a new record
    assert again.id != granted.id
    logged = session.scalars(select(AuditEntry).order_by(AuditEntry.id)).all()
    assert [(e.action, e.actor, e.detail["provider"]) for e in logged] == [
        ("consent.granted", "sina", "anthropic"),
        ("consent.revoked", "sina", "anthropic"),
        ("consent.granted", "sina", "anthropic"),
    ]


@pytest.mark.parametrize(
    ("provider", "data_class", "by"),
    [("Anthropic Inc", EVIDENCE, "sina"), ("anthropic", "everything", "sina"), ("anthropic", EVIDENCE, "  ")],
)
def test_a_consent_names_a_provider_a_class_of_data_and_a_person(
    provider: str, data_class: str, by: str, session: Session
) -> None:
    assert refused(lambda: consent.grant(session, provider, data_class, by)).code == "invalid_request"


def test_a_consent_is_never_deleted_edited_or_brought_back_even_through_plain_sql(session: Session) -> None:
    granted = consent.grant(session, "anthropic", EVIDENCE, "sina")
    session.commit()
    for statement in (
        "DELETE FROM consent",
        "UPDATE consent SET provider = 'elsewhere'",
        "UPDATE consent SET granted_by = 'someone else'",
        "UPDATE consent SET note = 'changed'",  # nothing but a revocation may touch the row
    ):
        with pytest.raises(DBAPIError, match="consent"):
            session.execute(text(statement))
        session.rollback()
    consent.revoke(session, granted.id, "sina")
    session.commit()
    with pytest.raises(DBAPIError, match="stays revoked"):
        session.execute(text("UPDATE consent SET revoked_at = NULL, revoked_by = NULL"))
    session.rollback()
    with pytest.raises(IntegrityError):  # two live grants for the same flow
        for _ in range(2):
            session.execute(
                text(
                    "INSERT INTO consent (id, provider, data_class, granted_by) VALUES (gen_random_uuid(), 'x', 'evidence', 'sql')"
                )
            )
    session.rollback()


# --- an agent that can reach a model is not run without consent and approval -------------------------------


def test_a_real_agent_is_not_started_without_consent_and_then_not_without_approval_to_spend(
    session: Session, frozen: DatasetVersion, agents: Agents, monkeypatch: pytest.MonkeyPatch
) -> None:
    nameless = add_agent(
        session, name="mystery", kind="real", harbor_agent="codex", kwargs={}, model="m", needs_network=True
    )
    agent = model_agent(session)
    session.commit()

    def start(name: str, which: AgentConfig) -> None:
        experiment = create_experiment(session, name, frozen.id, [agents["oracle"].id, which.id], 1)
        start_experiment(session, experiment.id)

    unknown = refused(lambda: start("no-provider", nameless))
    assert unknown.code == "provider_unknown"
    first = refused(lambda: start("no-consent", agent))
    assert (
        first.code == "consent_required"
        and TEST_PROVIDER in first.message
        and REPOSITORY_CONTENT in first.message
    )
    session.rollback()

    consent.grant(session, TEST_PROVIDER, EVIDENCE, "sina")  # consent to another class of data is not enough
    assert refused(lambda: start("wrong-class", agent)).code == "consent_required"
    session.rollback()
    granted = consent.grant(session, TEST_PROVIDER, REPOSITORY_CONTENT, "sina")
    session.commit()
    second = refused(lambda: start("no-approval", agent))
    assert second.code == "spend_not_approved" and "AES_PAID_CALLS_APPROVED" in second.message
    session.rollback()
    assert session.scalar(select(Job.id)) is None  # nothing was queued by any refusal

    monkeypatch.setenv("AES_PAID_CALLS_APPROVED", "1")
    get_settings.cache_clear()
    try:
        start("allowed", agent)  # a stand-in: no worker runs in this test, so nothing is launched
        session.commit()
        assert session.scalar(select(Job.id)) is not None
        # Consent taken back after the trials were queued: the worker checks again before each launch.
        assert (
            launch_problem(session, agent)
            == f"the credential variable {CREDENTIAL} is not set for the worker"
        )
        monkeypatch.setenv(CREDENTIAL, planted.ENV_VALUE)
        assert launch_problem(session, agent) is None
        consent.revoke(session, granted.id, "sina")
        assert launch_problem(session, agent).startswith("consent_required:")
        assert refused(lambda: start("after-revoke", agent)).code == "consent_required"
    finally:
        monkeypatch.delenv("AES_PAID_CALLS_APPROVED")
        get_settings.cache_clear()
    assert launch_problem(session, agents["oracle"]) is None  # an agent that calls no model needs neither


def test_an_agent_with_a_network_or_a_model_needs_both_whatever_it_is_labelled(
    session: Session, frozen: DatasetVersion
) -> None:
    networked = add_agent(
        session, name="sim-net", kind="simulated", harbor_agent="x:Y", kwargs={}, needs_network=True
    )
    modelled = add_agent(
        session, name="sim-model", kind="simulated", harbor_agent="x:Y", kwargs={}, model="m"
    )
    session.commit()
    for agent in (networked, modelled):
        assert consent.can_reach_model(agent)
        experiment = create_experiment(session, f"run-{agent.name}", frozen.id, [agent.id], 1)
        assert (
            refused(lambda experiment=experiment: start_experiment(session, experiment.id)).code
            == "provider_unknown"
        )


# --- the registry: what was run here, and a credential by name only ----------------------------------------


def test_a_registered_agent_is_real_unverified_and_carries_only_the_name_of_its_credential(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(CREDENTIAL, planted.ENV_VALUE)

    agent = model_agent(session)
    session.commit()

    assert (agent.kind, agent.verification, agent.needs_network) == ("real", "unverified", True)
    assert (agent.provider, agent.credential_env, agent.registered_by) == (TEST_PROVIDER, CREDENTIAL, "sina")
    assert agent.config_hash == config_hash("codex", "some-model", {}, True)
    row = session.execute(
        text("SELECT to_jsonb(a)::text FROM agent_config a WHERE name = 'codex-pilot'")
    ).scalar()
    assert CREDENTIAL in row and planted.ENV_VALUE not in row
    entry = session.scalars(select(AuditEntry).where(AuditEntry.action == "agent.registered")).one()
    assert (entry.actor, entry.subject, entry.detail["credential_env"]) == (
        "sina",
        "agent:codex-pilot",
        CREDENTIAL,
    )
    assert planted.ENV_VALUE not in str(entry.detail)
    with pytest.raises(DBAPIError, match="never changes"):
        session.execute(
            text("UPDATE agent_config SET credential_env = 'OTHER_KEY' WHERE name = 'codex-pilot'")
        )
    session.rollback()
    with pytest.raises(DBAPIError, match="never changes"):
        session.execute(text("UPDATE agent_config SET provider = 'elsewhere' WHERE name = 'codex-pilot'"))
    session.rollback()


@pytest.mark.parametrize(
    "change",
    [
        {"harbor_agent": "evil.module:Agent"},  # an import path is code Harbor would load on the host
        {"harbor_agent": "oracle"},
        {"name": "Has Spaces"},
        {"credential_env": "sk-not-a-name-but-a-value"},
        {"credential_env": "lowercase_key"},
        {"credential_env": "CODEX_HOME"},  # does not read as a credential, so its value would not be redacted
        {"provider": "Open AI"},
        {"model": ""},
        {"registered_by": " "},
    ],
)
def test_a_registration_is_refused_when_it_names_code_a_value_or_nobody(
    change: dict[str, str], session: Session
) -> None:
    given = {"name": "pilot", "harbor_agent": "codex", "model": "m", "provider": "openai",
             "credential_env": "OPENAI_API_KEY", "registered_by": "sina"}  # fmt: skip
    assert refused(lambda: register_agent(session, **{**given, **change})).code == "agent_refused"
    assert session.scalar(select(AgentConfig.id)) is None


def test_an_agent_is_registered_once_under_a_name(session: Session) -> None:
    model_agent(session)
    assert (
        refused(lambda: model_agent(session)).code == "agent_exists"
    )  # a clash with what exists, not bad input


def test_only_the_named_credential_reaches_harbor_and_only_for_the_agent_that_names_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv(CREDENTIAL, planted.ENV_VALUE)
    monkeypatch.setenv("OPENAI_API_KEY", planted.OPENAI_KEY)  # another credential in the worker's environment
    runner = HarborRunner(get_settings())
    named = TrialSpec(tmp_path, "job", "codex", "m", {}, True, CREDENTIAL)
    plain = TrialSpec(tmp_path, "job", "oracle", None, {}, False)

    assert runner.environment(named)[CREDENTIAL] == planted.ENV_VALUE
    assert "OPENAI_API_KEY" not in runner.environment(named)
    assert (
        set(runner.environment(named)) - {CREDENTIAL}
        == set(runner.environment(plain))
        == set(runner.environment())
    )
    assert planted.ENV_VALUE not in " ".join(runner.command(named))  # never on a command line
    monkeypatch.delenv(CREDENTIAL)
    assert CREDENTIAL not in runner.environment(named)


# --- an agent that needs the network runs under Harbor's policy, not on an open network -------------------


def test_a_networked_agent_is_given_a_copy_of_the_task_under_harbor_s_network_policy(
    session: Session, frozen: DatasetVersion, agents: Agents
) -> None:
    job = running_job(session, frozen, agents)
    attempt = session.get_one(Attempt, job.attempt_id)
    stored = Path(attempt.task_version.path)
    before = dir_digest(stored)

    copy = restricted_task(get_settings(), attempt, 0)

    assert tomllib.loads((copy / "task.toml").read_text())["agent"]["network_mode"] == "no-network"
    assert "network_mode" not in tomllib.loads((stored / "task.toml").read_text())["agent"]
    assert dir_digest(stored) == before == attempt.task_version.digest  # the stored task is untouched
    assert copy.is_relative_to(get_settings().jobs_dir) and not copy.is_relative_to(get_settings().task_store)
    assert {p.name for p in copy.iterdir()} == {p.name for p in stored.iterdir()}
    assert restricted_task(get_settings(), attempt, 0) == copy  # the same try again changes nothing
    assert build_spec(attempt, 0, run_dir=copy).task_dir == copy and build_spec(attempt, 0).task_dir == stored


@pytest.mark.parametrize(
    ("config", "problem"),
    [
        ('[agent]\nnetwork_mode = "public"\n', "only under"),
        ('agent = { user = "coder" }\n', "cannot be set"),
        ('agent = "coder"\n', "cannot be set"),
        # Found by the independent review: a line of a string that reads as the table's header.
        ('title = """\n[agent]\n"""\n', "cannot be set"),
        ('[metadata]\nd = """\n[agent]\n"""\n[agent]\ntimeout_sec = 5\n', "cannot be set"),
        # Found by the independent security review: a task's own allow-list could name this machine, and a
        # policy set per step overrides the agent's.
        ('[agent]\nnetwork_mode = "allowlist"\nallowed_hosts = ["host.docker.internal"]\n', "only under"),
        ('[agent]\nuser = "coder"\n[[steps]]\nname = "a"\n[steps.agent]\nnetwork_mode = "public"\n', "steps"),
    ],
)
def test_a_task_that_cannot_be_put_under_the_policy_is_not_launched(config: str, problem: str) -> None:
    with pytest.raises(ValueError, match=problem):
        under_policy(config)


def test_a_task_without_an_agent_table_gets_one_and_a_task_already_under_the_policy_is_kept() -> None:
    for config, expected in (
        ('version = "1.0"\n', {"network_mode": "no-network"}),
        ('[agent]  \nuser = "coder"\n[verifier]\nuser = "root"\n', {"network_mode": "no-network", "user": "coder"}),
        ('[agent]\nnetwork_mode = "no-network"\n', {"network_mode": "no-network"}),
    ):  # fmt: skip
        assert tomllib.loads(under_policy(config))["agent"] == expected
    assert tomllib.loads(under_policy('[agent]\nuser = "coder"\n[verifier]\nuser = "root"\n'))[
        "verifier"
    ] == {"user": "root"}


def test_the_worker_leaves_a_refused_trial_unlaunched_with_the_reason(
    session: Session, frozen: DatasetVersion, real_allowed: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Queued while allowed, then the consent is revoked: the worker records why and starts nothing."""
    from agenteval import worker

    agent = model_agent(session)
    experiment = create_experiment(session, "queued-then-revoked", frozen.id, [agent.id], 1)
    start_experiment(session, experiment.id)
    job = claim(session)
    live = consent.live(session, TEST_PROVIDER, REPOSITORY_CONTENT)
    consent.revoke(session, live.id, "sina")
    session.commit()
    launched = []
    runner = HarborRunner(get_settings())
    monkeypatch.setattr(runner, "launch", lambda spec: launched.append(spec))
    monkeypatch.setenv(CREDENTIAL, planted.ENV_VALUE)

    worker.execute(runner, job.id)

    session.expire_all()
    attempt = session.get_one(Attempt, job.attempt_id)
    ended = session.get_one(Job, job.id)
    assert launched == [] and attempt.state == "infra_failed"
    assert ended.state == "failed" and ended.error.startswith("consent_required:")
    assert planted.ENV_VALUE not in (ended.error or "") and os.environ[CREDENTIAL] == planted.ENV_VALUE
    assert session.scalar(select(Consent.revoked_by)) == "sina"
