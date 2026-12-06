"""The pilot's rehearsal on a real container, at zero cost (docs/PILOT-GATE.md, ADR 0015).

A stand-in takes the paid agent's place: the fixture agent, labelled simulated, which every gate treats
as it will treat the pilot's agent because it needs the network. It calls no model and spends nothing.
Each gate refuses it in turn, through the services and the worker's own check that the pilot will go
through. The one trial that is then allowed runs through the worker's own command under Harbor's network
policy, and because it records no cost, the worker launches none after it.

`uv run pytest -m docker tests/test_e2e_pilot.py -s` prints each refusal as it is given.
"""

import threading

import planted
import pytest
from conftest import TABLES, TEST_PROVIDER
from sqlalchemy import select, text
from sqlalchemy.orm import Session
from test_e2e import _experiment_state, _leftovers, _wait

from agenteval import consent, worker
from agenteval.agents import FIXTURE, TASK_PREFIX, add_agent
from agenteval.config import get_settings
from agenteval.experiments import ExperimentError, create_experiment, start_experiment
from agenteval.judge_request import REPOSITORY_CONTENT
from agenteval.models import Attempt, DatasetVersion, Job

pytestmark = pytest.mark.docker
CREDENTIAL = "AES_REHEARSAL_API_KEY"
SWITCHES = ("AES_PAID_CALLS_APPROVED", "AES_PAID_CALLS_CAP_USD", "AES_WORKER_CONCURRENCY", CREDENTIAL)


def test_each_gate_refuses_the_stand_in_and_one_unrecorded_cost_ends_the_run(
    session: Session, frozen: DatasetVersion, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent = add_agent(
        session, name="pilot-stand-in", kind="simulated", harbor_agent=FIXTURE, needs_network=True,
        kwargs={"patch": f"{TASK_PREFIX}controls/alt-fix.patch", "variant": "alt-fix"},
        provider=TEST_PROVIDER, credential_env=CREDENTIAL,
    )  # fmt: skip
    session.commit()

    def say(step: str, outcome: str | None) -> str:
        print(f"[rehearsal] {step}: {outcome or 'allowed'}")
        return outcome or "allowed"

    def setenv(name: str, value: str) -> None:
        monkeypatch.setenv(name, value)
        get_settings.cache_clear()

    def start(name: str) -> str | None:
        """Lay out three trials of the stand-in and try to start them. The refusal, or None."""
        experiment = create_experiment(session, name, frozen.id, [agent.id], 3)
        try:
            start_experiment(session, experiment.id)
        except ExperimentError as refusal:
            session.rollback()
            return f"{refusal.code}: {refusal.message}"
        session.commit()
        return None

    try:
        assert say("start, nothing allowed", start("pilot-rehearsal")).startswith("consent_required:")
        granted = consent.grant(session, TEST_PROVIDER, REPOSITORY_CONTENT, "the rehearsal")
        session.commit()
        assert say("start, consent recorded", start("pilot-rehearsal")).startswith("spend_not_approved:")
        setenv("AES_PAID_CALLS_APPROVED", "1")
        assert say("start, spend switched on", start("pilot-rehearsal")).startswith("spend_cap_required:")
        setenv("AES_PAID_CALLS_CAP_USD", "5.00")
        assert say("start, approved up to $5.00", start("pilot-rehearsal")) == "allowed"

        check = lambda: worker.launch_problem(session, agent)  # the worker's own check
        assert say("launch check, no credential", check()).startswith(f"the credential variable {CREDENTIAL}")
        setenv(CREDENTIAL, planted.ENV_VALUE)
        assert say("launch check, two worker slots", check()).startswith("paid trials run one at a time")
        setenv("AES_WORKER_CONCURRENCY", "1")
        assert say("launch check, one worker slot", check()) == "allowed"

        stop = threading.Event()
        thread = threading.Thread(target=worker.run, kwargs={"stop": stop}, daemon=True)
        thread.start()
        experiment_id = session.scalar(text("SELECT id FROM experiment WHERE name = 'pilot-rehearsal'"))
        try:
            _wait(lambda: _experiment_state(experiment_id) != "running", 900, "the rehearsal to end")
        finally:
            stop.set()
            thread.join(timeout=180)

        session.expire_all()
        attempts = session.scalars(select(Attempt).order_by(Attempt.finished_at)).all()
        jobs = session.scalars(select(Job).order_by(Job.finished_at)).all()
        ran, *refused = attempts
        for attempt in attempts:
            error = next(job.error for job in jobs if job.attempt_id == attempt.id)
            say(
                f"trial {attempt.attempt_no}",
                f"{attempt.state}, network {attempt.network_enforcement}, cost {attempt.cost_usd}, "
                f"scores {sorted((r.evaluator_id, r.score) for r in attempt.results)}, error {error}",
            )
        assert (ran.state, ran.network_enforcement, ran.cost_usd) == ("finished", "harbor-policy", None)
        assert {result.evaluator_id: result.score for result in ran.results}["fixes-the-bug"] == 1.0
        assert [attempt.state for attempt in refused] == ["infra_failed", "infra_failed"]
        assert sum(1 for job in jobs if job.harbor_pid is not None) == 1  # Harbor was launched once
        assert all(job.error.startswith("cost_unverifiable:") for job in jobs if job.harbor_pid is None)
        assert _experiment_state(experiment_id) == "partial"

        assert say("start again, a cost is unknown", start("pilot-again")).startswith("cost_unverifiable:")
        consent.revoke(session, granted.id, "the rehearsal")
        session.commit()
        assert say("start again, consent revoked", start("pilot-again")).startswith("consent_required:")

        stored = "".join(
            row for table in TABLES.split(", ") for (row,) in session.execute(text(f"SELECT to_jsonb(t)::text FROM {table} t"))
        )  # fmt: skip
        logs = b"".join(
            path.read_bytes() for path in get_settings().jobs_dir.glob(f"{ran.id}-t0.*") if path.is_file()
        )
        assert (
            CREDENTIAL in stored
            and planted.ENV_VALUE not in stored
            and planted.ENV_VALUE.encode() not in logs
        )
        say("the credential", f"named {CREDENTIAL} in the database; its value is in no table and no job log")
        assert _leftovers() == []
    finally:
        for name in SWITCHES:
            monkeypatch.delenv(name, raising=False)
        get_settings.cache_clear()
