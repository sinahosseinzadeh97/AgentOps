"""Every phase of a networked trial runs under a policy, and the version of an agent's tool is pinned,
passed on and recorded (second phase, item 2).

Without containers. That the policy holds on a real container is in tests/test_e2e_judges.py; what each
phase reached before it did is in spikes/host_api_reach.sh.
"""

import json
import re
import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest
import trials
from conftest import DEMO_TASK, TEST_PROVIDER
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from trials import PASS

from agenteval import worker
from agenteval.agents import FIXTURE, add_agent, config_hash, register_agent
from agenteval.api import app
from agenteval.cli import main as aes
from agenteval.config import get_settings
from agenteval.experiments import ExperimentError, create_experiment, start_experiment
from agenteval.harbor import (
    INSTALL_HOSTS,
    HarborRunner,
    TrialOutcome,
    TrialSpec,
    network_phases,
    parse_result,
)
from agenteval.models import AgentConfig, Attempt, DatasetVersion, Job
from agenteval.queue import claim
from agenteval.worker import launch_problem, under_policy

client = TestClient(app)
Agents = dict[str, AgentConfig]
CREDENTIAL = "AES_TEST_PROVIDER_API_KEY"
CODEX_LOGIN = "CODEX_AUTH_JSON_PATH"
PHASES = ("setup", "agent", "verifier")
CLOSED = {"policy": "no-network", "hosts": [], "model_host": False}
ALL_CLOSED = {phase: CLOSED for phase in PHASES}
# No interface at all, for the container's whole life.
NO_INTERFACE = {phase: {"policy": "none", "hosts": [], "model_host": False} for phase in PHASES}


class Played:
    """Stands in for Harbor: a launch ends at once and leaves the outcome the test names for it."""

    def __init__(self, *outcomes: TrialOutcome) -> None:
        self.settings, self.outcomes, self.specs = get_settings(), list(outcomes), []

    def launch(self, spec: TrialSpec) -> SimpleNamespace:
        self.specs.append(spec)
        return SimpleNamespace(pid=1, poll=lambda: 0)

    def events_path(self, job_name: str) -> Path:
        return self.settings.jobs_dir / f"{job_name}.events.ndjson"

    def collect(self, job_name: str) -> TrialOutcome:
        return self.outcomes.pop(0)

    def remove_leftovers(self, job_name: str) -> None:
        pass


def run_one(
    session: Session, frozen: DatasetVersion, agent: AgentConfig, runner: Played
) -> tuple[Attempt, Job]:
    """One trial of `agent` through the worker's own `execute`, with `runner` in Harbor's place."""
    start_experiment(session, create_experiment(session, f"one-{agent.name}", frozen.id, [agent.id], 1).id)
    job = claim(session)
    session.commit()
    worker.execute(runner, job.id)  # type: ignore[arg-type]
    session.expire_all()
    return session.get_one(Attempt, job.attempt_id), session.get_one(Job, job.id)


def registered(session: Session, name: str = "codex-pilot", **changes: object) -> AgentConfig:
    given = {"harbor_agent": "codex", "model": "some-model", "provider": TEST_PROVIDER,
             "credential_env": CREDENTIAL, "registered_by": "sina"}  # fmt: skip
    return register_agent(session, name=name, **{**given, **changes})  # type: ignore[arg-type]


def stand_in(session: Session) -> AgentConfig:
    """A fixture agent that needs the network, as the pilot's rehearsal uses: every gate treats it as paid."""
    return add_agent(
        session, name="net-stand-in", kind="simulated", harbor_agent=FIXTURE, kwargs={}, needs_network=True,
        provider=TEST_PROVIDER,
    )  # fmt: skip


def opened(command: list[str], flag: str) -> list[str]:
    return [command[at + 1] for at, word in enumerate(command) if word == flag]


# --- the policy covers setup, the agent and the verifier ----------------------------------------------------


def test_the_copy_of_a_task_closes_setup_the_agent_and_the_verifier() -> None:
    task = tomllib.loads(under_policy((DEMO_TASK / "task.toml").read_text()))

    assert [task[table]["network_mode"] for table in ("environment", "agent", "verifier")] == [
        "no-network"
    ] * 3
    assert not any("allowed_hosts" in task[table] for table in ("environment", "agent", "verifier"))
    # Nothing else of the task changed.
    assert (task["environment"]["cpus"], task["agent"]["user"], task["verifier"]["user"]) == (
        1,
        "coder",
        "root",
    )
    bare = tomllib.loads(under_policy('version = "1.0"\n'))
    assert {table: bare[table] for table in ("environment", "agent", "verifier")} == {
        table: {"network_mode": "no-network"} for table in ("environment", "agent", "verifier")
    }


@pytest.mark.parametrize(
    ("config", "problem"),
    [
        ('[verifier]\nnetwork_mode = "public"\n', "only under"),
        ('[environment]\nnetwork_mode = "public"\n', "only under"),
        # A task's own allow-list could name this machine, in any phase.
        ('[verifier]\nnetwork_mode = "allowlist"\nallowed_hosts = ["host.docker.internal"]\n', "only under"),
        (
            '[environment]\nnetwork_mode = "allowlist"\nallowed_hosts = ["host.docker.internal"]\n',
            "only under",
        ),
        ('[environment]\nnetwork_mode = "no-network"\nallowed_hosts = []\n', "only under"),
        ('verifier = { user = "root" }\n', "cannot be set"),
        ('environment = "small"\n', "cannot be set"),
        ('title = """\n[verifier]\n"""\n[verifier]\nuser = "root"\n', "cannot be set"),
        # A verifier in a container of its own starts on that container's network, which is not ours to set.
        ('[verifier]\nenvironment_mode = "separate"\n', "environment of its own"),
        ('[verifier]\nuser = "root"\n[verifier.environment]\ncpus = 1\n', "environment of its own"),
        # A sub-table with no header of its own above it: the line has nowhere to go.
        ('[verifier.env]\nA = "1"\n', "cannot be set"),
        # Hosts of its own with no policy named: the refusal says what the task really asks for.
        ('[agent]\nallowed_hosts = ["a.example"]\n', "lists hosts of its own"),
    ],
)
def test_a_task_that_keeps_a_phase_open_is_not_launched(config: str, problem: str) -> None:
    with pytest.raises(ValueError, match=problem):
        under_policy(config)


def test_setup_is_opened_only_to_the_hosts_harbor_s_install_of_that_agent_was_measured_to_need(
    tmp_path: Path,
) -> None:
    runner = HarborRunner(get_settings())
    codex = runner.command(TrialSpec(tmp_path, "job", "codex", "m", {}, True, CREDENTIAL))
    fixture = runner.command(TrialSpec(tmp_path, "job", FIXTURE, None, {}, True))
    offline = runner.command(TrialSpec(tmp_path, "job", "oracle", None, {}, False))

    assert opened(codex, "--allow-environment-host") == list(INSTALL_HOSTS["codex"]) != []
    assert opened(fixture, "--allow-environment-host") == opened(offline, "--allow-environment-host") == []
    # Nothing is ever opened for the verifier, and no host of this machine is in any list.
    assert not any("--allow-verifier-host" in command for command in (codex, fixture, offline))
    # Every opened host is a public name spelled out: no address, no wildcard, no name for this machine.
    public = re.compile(r"(?:[a-z0-9-]+\.)+[a-z]{2,}")
    for hosts in INSTALL_HOSTS.values():
        assert all(public.fullmatch(host) for host in hosts), hosts
        assert not any(host.endswith((".internal", ".local", ".localhost", ".test")) for host in hosts)


def test_what_each_phase_was_launched_under_is_what_the_record_says(tmp_path: Path) -> None:
    offline = TrialSpec(tmp_path, "job", "oracle", None, {}, False)
    fixture = TrialSpec(tmp_path, "job", FIXTURE, None, {}, True)
    signed_in = TrialSpec(tmp_path, "job", "codex", "m", {}, True, CODEX_LOGIN)
    keyed = TrialSpec(tmp_path, "job", "codex", "m", {}, True, CREDENTIAL)

    # No interface at all, for the container's whole life.
    assert network_phases(offline) == NO_INTERFACE
    assert network_phases(fixture) == ALL_CLOSED
    assert network_phases(signed_in) == {
        "setup": {"policy": "no-network", "hosts": list(INSTALL_HOSTS["codex"]), "model_host": False},
        "agent": {"policy": "no-network", "hosts": ["chatgpt.com", "auth.openai.com"], "model_host": False},
        "verifier": CLOSED,
    }
    # With no host named for the agent's phase, Harbor opens the host of the agent's model itself. Which
    # host is Harbor's choice, so the record says it was left to Harbor, not that nothing was open.
    assert network_phases(keyed)["agent"] == {"policy": "no-network", "hosts": [], "model_host": True}
    claude = TrialSpec(tmp_path, "job", "claude-code", "m", {}, True, "CLAUDE_CODE_OAUTH_TOKEN")
    assert network_phases(claude) == {
        "setup": {
            "policy": "no-network",
            "hosts": ["deb.debian.org", "downloads.claude.ai"],
            "model_host": False,
        },
        "agent": {"policy": "no-network", "hosts": [], "model_host": True},
        "verifier": CLOSED,
    }
    runner = HarborRunner(get_settings())
    assert opened(runner.command(claude), "--allow-environment-host") == [
        "deb.debian.org",
        "downloads.claude.ai",
    ]
    assert opened(runner.command(claude), "--allow-agent-host") == []
    # The record is read off the same command Harbor is given.
    command = HarborRunner(get_settings()).command(signed_in)
    assert opened(command, "--allow-environment-host") == network_phases(signed_in)["setup"]["hosts"]
    assert opened(command, "--allow-agent-host") == network_phases(signed_in)["agent"]["hosts"]


def test_the_worker_records_each_phase_s_policy_when_it_launches_and_nothing_for_a_trial_it_refuses(
    session: Session, frozen: DatasetVersion, agents: Agents, real_allowed: None
) -> None:
    unset = registered(session)  # its credential variable is not set: refused before launch
    refused, job = run_one(session, frozen, unset, Played())
    networked, _ = run_one(session, frozen, stand_in(session), Played(TrialOutcome(rewards=PASS)))
    offline, _ = run_one(session, frozen, agents["oracle"], Played(TrialOutcome(rewards=PASS)))

    assert (networked.network_enforcement, networked.network_phases) == ("harbor-policy", ALL_CLOSED)
    assert (offline.network_enforcement, offline.network_phases) == ("none-overlay", NO_INTERFACE)
    copy = get_settings().jobs_dir / f"{networked.id}-t0.task" / DEMO_TASK.name / "task.toml"
    closed = tomllib.loads(copy.read_text())
    assert [closed[table]["network_mode"] for table in ("environment", "agent", "verifier")] == [
        "no-network"
    ] * 3
    assert job.error.startswith("the credential variable")
    assert (refused.state, refused.network_enforcement, refused.network_phases) == (
        "infra_failed",
        None,
        None,
    )
    stored = session.execute(
        text("SELECT network_phases IS NULL FROM attempt WHERE id = :id"), {"id": refused.id}
    )
    assert stored.scalar_one() is True  # SQL NULL, not a JSON null: nothing was launched


def test_a_try_refused_after_an_earlier_try_was_launched_leaves_no_stale_record(
    session: Session, frozen: DatasetVersion, agents: Agents, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = Played(TrialOutcome(agent_version="1.0.0"))  # launched and left no verdict: it is tried again
    attempt, _ = run_one(session, frozen, agents["oracle"], runner)
    assert (attempt.state, attempt.try_no, attempt.network_phases) == ("pending", 1, NO_INTERFACE)

    monkeypatch.setattr(worker, "task_problem", lambda _: "the stored files changed")
    job = claim(session)
    session.commit()
    worker.execute(runner, job.id)  # type: ignore[arg-type]

    session.expire_all()
    ended = session.get_one(Attempt, attempt.id)
    assert (ended.state, ended.network_enforcement, ended.network_phases) == ("infra_failed", None, None)
    assert ended.agent_version is None and len(runner.specs) == 1  # the second try launched nothing


def test_a_real_agent_whose_install_nobody_measured_is_refused_when_registered_and_before_launch(
    session: Session, frozen: DatasetVersion, real_allowed: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Setup is closed except for measured hosts. An install that needs others would fail inside a trial
    that was already launched, and for a paid agent one such trial stops every later one."""
    monkeypatch.setenv(CREDENTIAL, "not-a-real-value")
    with pytest.raises(ExperimentError) as refused:
        registered(session, "aider-pilot", harbor_agent="aider")
    assert refused.value.code == "agent_refused" and "nobody has measured" in refused.value.message
    assert "spikes/agent_install.sh" in refused.value.message
    # One recorded some other way, or before its hosts were taken off the list, is stopped by the worker.
    unmeasured = add_agent(
        session, name="aider-pilot", kind="real", harbor_agent="aider", kwargs={}, model="m", needs_network=True,
        provider=TEST_PROVIDER, credential_env=CREDENTIAL,
    )  # fmt: skip
    runner = Played()

    attempt, job = run_one(session, frozen, unmeasured, runner)

    assert runner.specs == [] and (attempt.state, attempt.network_enforcement) == ("infra_failed", None)
    assert "nobody has measured" in job.error and "aider" in job.error
    assert launch_problem(session, registered(session)) is None  # Codex's was measured
    assert launch_problem(session, registered(session, "claude-pilot", harbor_agent="claude-code")) is None
    assert launch_problem(session, stand_in(session)) is None  # a stand-in installs nothing


def test_the_database_refuses_a_phase_recorded_as_open_or_left_out(
    session: Session, frozen: DatasetVersion, agents: Agents, real_allowed: None
) -> None:
    networked, _ = run_one(session, frozen, stand_in(session), Played(TrialOutcome(rewards=PASS)))
    offline, _ = run_one(session, frozen, agents["oracle"], Played(TrialOutcome(rewards=PASS)))
    session.commit()

    def refused(attempt: Attempt, phases: object, constraint: str) -> None:
        with pytest.raises(IntegrityError, match=f"attempt_network_phases_{constraint}"):
            session.execute(
                text("UPDATE attempt SET network_phases = CAST(:phases AS jsonb) WHERE id = :id"),
                {"phases": json.dumps(phases), "id": attempt.id},
            )
        session.rollback()

    def open_to(*hosts: object) -> dict[str, object]:
        return {"policy": "no-network", "hosts": list(hosts), "model_host": False}

    for phases in (
        {"setup": CLOSED, "agent": CLOSED},  # the verifier's phase is not there
        {**ALL_CLOSED, "agent": {"policy": "no-network", "model_host": False}},
        {**ALL_CLOSED, "agent": {"policy": "no-network", "hosts": []}},
        [],
        # An allow-list of everything is an open phase by another name.
        {**ALL_CLOSED, "setup": open_to("*")},
        {**ALL_CLOSED, "setup": open_to("0.0.0.0/0")},
        {**ALL_CLOSED, "setup": open_to("*.example.com")},
        {**ALL_CLOSED, "setup": open_to("")},
        {**ALL_CLOSED, "setup": open_to(7)},
        # Harbor opens a model's host in the agent's phase only.
        {**ALL_CLOSED, "verifier": {**CLOSED, "model_host": True}},
        {**ALL_CLOSED, "setup": {**CLOSED, "model_host": True}},
    ):
        refused(networked, phases, "shape")
    for phases in (  # no interface means no hosts, and no model's host either
        {**NO_INTERFACE, "agent": {"policy": "none", "hosts": ["api.example.com"], "model_host": False}},
        {**NO_INTERFACE, "agent": {"policy": "none", "hosts": [], "model_host": True}},
    ):
        refused(offline, phases, "shape")
    # A policy that is neither of the two is refused by one check or the other.
    refused(
        networked,
        {**ALL_CLOSED, "verifier": {"policy": "public", "hosts": [], "model_host": False}},
        "(shape|mechanism)",
    )
    refused(
        networked,
        {**ALL_CLOSED, "setup": {"policy": "open", "hosts": [], "model_host": False}},
        "(shape|mechanism)",
    )
    # The record and the mechanism say the same thing, in every phase.
    refused(offline, ALL_CLOSED, "mechanism")
    refused(networked, NO_INTERFACE, "mechanism")
    refused(offline, {**NO_INTERFACE, "verifier": CLOSED}, "mechanism")
    with pytest.raises(IntegrityError, match="attempt_network_phases_launched"):
        session.execute(
            text("UPDATE attempt SET network_enforcement = NULL WHERE id = :id"), {"id": networked.id}
        )
    session.rollback()
    # What the worker itself writes is accepted: a named host under the policy, the model's host left to Harbor.
    written = {**ALL_CLOSED, "setup": open_to("deb.debian.org"), "agent": {**CLOSED, "model_host": True}}
    session.execute(
        text("UPDATE attempt SET network_phases = CAST(:phases AS jsonb) WHERE id = :id"),
        {"phases": json.dumps(written), "id": networked.id},
    )
    session.rollback()


# --- the version of the agent's tool ------------------------------------------------------------------------


def test_a_pinned_version_is_part_of_the_configuration_and_goes_to_harbor_on_every_launch(
    session: Session, frozen: DatasetVersion, real_allowed: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(CREDENTIAL, "not-a-real-value")
    agent = registered(session, version="0.174.0")
    runner = Played(TrialOutcome(rewards=PASS, agent_version="0.174.0"))

    attempt, _ = run_one(session, frozen, agent, runner)

    assert agent.kwargs == {"version": "0.174.0"}
    assert agent.config_hash == config_hash("codex", "some-model", {"version": "0.174.0"}, True)
    assert agent.config_hash != config_hash("codex", "some-model", {}, True)  # another version, another agent
    (spec,) = runner.specs
    assert opened(HarborRunner(get_settings()).command(spec), "--ak") == ["version=0.174.0"]
    assert (attempt.state, attempt.agent_version) == ("finished", "0.174.0")
    detail = session.execute(
        text("SELECT detail FROM audit_log WHERE action = 'agent.registered'")
    ).scalar_one()
    assert detail["config_hash"] == agent.config_hash


@pytest.mark.parametrize(
    "version",
    ["latest", "", "1", "1.0", "v1.2.3", " 1.2.3", "1.2.3\n", "0.174.0; curl evil", "0.174.0 && id", "$(id)",
     "1.2.3-" + "a" * 41, "01.02.03", "1.2.3-", "1.2.3--", "1.2.3-a..b", "1.2.3+build", "١.٢.٣"],
)  # fmt: skip
def test_a_version_is_three_numbers_and_never_a_word_or_a_command(version: str, session: Session) -> None:
    """Harbor writes the version into a shell command it runs in the container, and reads `1.10` as a number."""
    with pytest.raises(ExperimentError) as refused:
        registered(session, version=version)
    assert (
        refused.value.code == "agent_refused"
        and session.scalar(text("SELECT count(*) FROM agent_config")) == 0
    )
    assert registered(session, version="2.1.5-beta.1").kwargs == {"version": "2.1.5-beta.1"}
    assert registered(session, "other", model="m2", version="10.0.0-rc1").kwargs == {"version": "10.0.0-rc1"}


def test_an_agent_registered_without_a_version_says_so_everywhere_and_is_given_none(
    session: Session, frozen: DatasetVersion, real_allowed: None, monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:  # fmt: skip
    monkeypatch.setenv(CREDENTIAL, "not-a-real-value")
    unpinned, pinned = registered(session), registered(session, "codex-pinned", version="0.174.0")
    runner = Played(TrialOutcome(rewards=PASS, agent_version="0.175.2"))

    attempt, _ = run_one(session, frozen, unpinned, runner)
    session.commit()

    assert (
        unpinned.kwargs == {} and opened(HarborRunner(get_settings()).command(runner.specs[0]), "--ak") == []
    )
    assert attempt.agent_version == "0.175.2"  # what ran is recorded all the same
    registry = {agent["name"]: agent for agent in client.get("/agents/registry").json()}
    assert (registry["codex-pilot"]["version"], registry["codex-pinned"]["version"]) == (None, "0.174.0")
    shown = client.get(f"/attempts/{attempt.id}").json()
    assert (shown["agent"]["version"], shown["agent_version"]) == (None, "0.175.2")
    assert aes(["agent", "list"]) == 0
    listed = {line.split()[0]: line for line in capsys.readouterr().out.splitlines()}
    assert "version not pinned" in listed["codex-pilot"] and "latest" not in listed["codex-pilot"]
    assert "version 0.174.0" in listed[pinned.name]


def test_the_version_that_ran_is_read_from_harbor_s_result_and_is_unavailable_when_harbor_has_none(
    tmp_path: Path,
) -> None:
    def version(agent_info: object) -> str | None:
        path = tmp_path / "result.json"
        path.write_text(json.dumps({"agent_info": agent_info, "verifier_result": {"rewards": {"a": 1}}}))
        return parse_result(path).agent_version

    assert version({"name": "codex", "version": "0.174.0"}) == "0.174.0"
    assert version({"name": "fixture", "version": "1"}) == "1"
    assert version({"name": "oracle", "version": "1.0.0"}) == "1.0.0"
    # Harbor writes "unknown" for an agent that reports none. That is no version, and neither is junk.
    for absent in ({"name": "x", "version": "unknown"}, {"name": "x"}, None, "0.174.0", {"version": 174},
                   {"version": ""}, {"version": "1.0 <script>"}, {"version": "9" * 61},
                   # A version starts with a number: a word is a label somebody typed, not what ran.
                   {"version": "latest"}, {"version": "null"}, {"version": "True"}, {"version": "Unknown"},
                   {"version": "nan"}, {"version": "1.2.3\n"}):  # fmt: skip
        assert version(absent) is None, absent


def test_the_tool_s_own_word_about_its_version_is_shown_beside_what_harbor_recorded(
    session: Session, frozen: DatasetVersion, agents: Agents, tmp_path: Path
) -> None:
    """For a pinned agent Harbor records the version it was asked for, without asking the tool. The
    trajectory carries what the tool wrote about itself during the run: the two are shown side by side."""
    job = trials.running_job(session, frozen, agents, "fixture-alt-fix")
    trial = trials.write_trial(
        tmp_path, trajectory=trials.trajectory(), diff=trials.diff_adding("X = 1"), facts=trials.facts()
    )
    evidence = trials.gather_evidence(session, job, trial)
    worker.record(
        session,
        job.id,
        TrialOutcome(trial_dir=trial, rewards=PASS, agent_version="0.174.0"),
        evidence=evidence,
    )
    session.commit()

    shown = client.get(f"/attempts/{job.attempt_id}").json()

    assert (shown["agent_version"], shown["agent_version_logged"]) == ("0.174.0", "1")
    bare = trials.running_job(session, frozen, agents, "oracle")  # Harbor's oracle writes no trajectory
    worker.record(session, bare.id, TrialOutcome(rewards=PASS, agent_version="1.0.0"))
    session.commit()
    without = client.get(f"/attempts/{bare.attempt_id}").json()
    assert (without["agent_version"], without["agent_version_logged"]) == ("1.0.0", None)


def test_the_api_and_the_command_line_register_a_version_and_show_each_phase(
    session: Session, frozen: DatasetVersion, real_allowed: None, monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:  # fmt: skip
    body = {"name": "codex-api", "harbor_agent": "codex", "model": "m", "provider": TEST_PROVIDER,
            "credential_env": CREDENTIAL, "registered_by": "sina"}  # fmt: skip
    made = client.post("/agents", json={**body, "version": "0.174.0"})
    assert (made.status_code, made.json()["version"]) == (201, "0.174.0")
    for bad in ("latest", "1.0", "0.174.0; id"):
        assert client.post("/agents", json={**body, "name": "bad", "version": bad}).status_code == 422, bad
    assert aes(["agent", "add", "codex-cli", "--harbor-agent", "codex", "--model", "m2", "--provider", TEST_PROVIDER,
                "--credential-env", CREDENTIAL, "--by", "sina", "--version", "0.174.0"]) == 0  # fmt: skip
    assert "version 0.174.0" in capsys.readouterr().out
    session.expire_all()
    assert session.scalar(text("SELECT kwargs FROM agent_config WHERE name = 'codex-cli'")) == {
        "version": "0.174.0"
    }

    monkeypatch.setenv(CREDENTIAL, "not-a-real-value")
    agent = session.scalars(text("SELECT id FROM agent_config WHERE name = 'codex-api'")).one()
    attempt, _ = run_one(
        session,
        frozen,
        session.get_one(AgentConfig, agent),
        Played(TrialOutcome(rewards=PASS, agent_version="0.174.0")),
    )
    session.commit()
    shown = client.get(f"/attempts/{attempt.id}").json()
    assert shown["network_phases"]["setup"] == {
        "policy": "no-network", "hosts": list(INSTALL_HOSTS["codex"]), "model_host": False,
    }  # fmt: skip
    # An API key: the model's host is Harbor's to open, and the response says so.
    assert shown["network_phases"]["agent"] == {"policy": "no-network", "hosts": [], "model_host": True}
    assert shown["network_phases"]["verifier"] == CLOSED and shown["agent_version"] == "0.174.0"
    (listed,) = client.get(f"/experiments/{attempt.run.experiment_id}").json()["runs"][0]["attempts"]
    assert (listed["agent_version"], listed["network_phases"]) == ("0.174.0", shown["network_phases"])
