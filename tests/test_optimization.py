"""The optimization loop as a service: sessions, candidates and their state machine, the gate's verdict
taking effect, the sealed held-out split, rollback, the limits and the ledger.

No container runs here. Trials are recorded as the worker records them, with the scores the simulated
agent's instruction file leads to (trials.simulated_rewards). The same loop on real containers is in
tests/test_e2e_optimization.py. None of these numbers is evidence about an agent.
"""

import uuid
from decimal import Decimal

import pytest
import trials
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from agenteval import bundles, optimization
from agenteval.agents import BUNDLE_MARK, add_agent
from agenteval.db import session_scope
from agenteval.experiments import ExperimentError, cancel_experiment, create_experiment
from agenteval.guardian import add_policy, read_policy
from agenteval.harbor import TrialOutcome
from agenteval.models import (
    AgentConfig,
    Attempt,
    DatasetVersion,
    Experiment,
    HoldoutEvaluation,
    LedgerEntry,
    OptimizationCandidate,
    OptimizationSession,
    Run,
)
from agenteval.queue import claim
from agenteval.states import InvalidTransition, transition
from agenteval.tasks import create_dataset_version, freeze_dataset
from agenteval.worker import record

Agents = dict[str, AgentConfig]
TAX = "ledgerly--tax-rounding-half-up"
BASELINE = "sim: default = wrong-fix\n"
# Solves six of the seven development tasks, and every held-out one.
SIX = f"sim: default = alt-fix\nsim: {TAX} = wrong-fix\n"
# Solves all seven, and edits an existing test on the seventh: the aggregate rises, tests-untouched falls.
EDITS_TESTS = f"sim: default = alt-fix\nsim: {TAX} = edits-tests\n"
SEVEN = "sim: default = alt-fix\n"
DEVELOPMENT, HELD_OUT = 7, 4


def start(
    session: Session, benchmark: DatasetVersion, agents: Agents, **overrides: object
) -> OptimizationSession:
    """A session on the full benchmark with the simulated agent, its baseline trials queued."""
    settings: dict[str, object] = {
        "name": "loop",
        "agent_config_id": agents["sim-instructed"].id,
        "dataset_version_id": benchmark.id,
        "baseline_bundle_id": bundles.add_bundle(session, "sim", BASELINE).id,
        "attempts_per_task": 1,
        "max_iterations": 3,
        "attempt_budget": 100,
        "cost_budget_usd": None,
        "created_by": "sina",
    }
    opened = optimization.start_session(session, **{**settings, **overrides})  # type: ignore[arg-type]
    session.commit()
    return opened


def evaluated(
    session: Session, opened: OptimizationSession, content: str, **run: object
) -> OptimizationCandidate:
    """A candidate proposed, approved, run to the end of its development trials, and put to the gate."""
    trials.run_queued(session)  # whatever the session queued before, such as held-out trials, ends first
    candidate = optimization.propose(session, opened.id, content=content, proposed_by="sina")
    optimization.approve(session, candidate.id, by="sina")
    optimization.evaluate(session, candidate.id)
    session.commit()
    trials.run_queued(session, **run)  # type: ignore[arg-type]
    decided = optimization.decide(session, candidate.id)
    session.commit()
    return decided


def tasks_of(session: Session, experiment_id: uuid.UUID | None) -> set[str]:
    attempts = session.scalars(select(Attempt).join(Run).where(Run.experiment_id == experiment_id))
    return {attempt.task_version.task_key for attempt in attempts}


def splits(benchmark: DatasetVersion) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {"development": set(), "held-out": set()}
    for member in benchmark.members:
        found[member.split].add(member.task_version.task_key)
    return found


def refusal(action: object, *arguments: object, **named: object) -> ExperimentError:
    with pytest.raises(ExperimentError) as error:
        action(*arguments, **named)  # type: ignore[operator]
    return error.value


# --- a session and its baseline ----------------------------------------------------------------------


def test_a_session_starts_with_its_baseline_as_champion_running_on_development_tasks_only(
    session: Session, benchmark: DatasetVersion, agents: Agents
) -> None:
    opened = start(session, benchmark, agents)

    (baseline,) = opened.candidates
    assert (baseline.seq, baseline.source, baseline.state) == (0, "baseline", "accepted")
    assert (baseline.approved_by, baseline.decision["verdict"]) == ("sina", "baseline")  # type: ignore[index]
    assert opened.champion_candidate_id == baseline.id
    assert [(change.cause, change.actor) for change in opened.champion_changes] == [("baseline", "sina")]
    experiment = session.get_one(Experiment, baseline.dev_experiment_id)
    assert (experiment.split, experiment.state, experiment.name) == (
        "development",
        "running",
        "opt.loop.c0.dev",
    )
    assert experiment.runs[0].instruction_bundle_id == baseline.bundle_id
    assert tasks_of(session, experiment.id) == splits(benchmark)["development"]
    (entry,) = opened.ledger
    assert (entry.kind, entry.purpose, entry.attempts, entry.cost_usd) == ("reserved", "baseline", 7, None)


def test_a_session_is_refused_for_what_it_could_not_run_or_account_for(
    session: Session, benchmark: DatasetVersion, agents: Agents, frozen: DatasetVersion
) -> None:
    real = add_agent(
        session, name="model", kind="real", harbor_agent="codex", model="m", needs_network=True,
        kwargs={"instructions": BUNDLE_MARK},
    )  # fmt: skip
    draft = DatasetVersion(id=uuid.uuid4(), name="draft", version=1)
    session.add(draft)
    session.commit()
    cases = [
        ({"agent_config_id": agents["oracle"].id}, "agent_takes_no_instructions"),
        ({"agent_config_id": real.id}, "cost_budget_required"),
        ({"dataset_version_id": draft.id}, "dataset_not_frozen"),
        ({"baseline_bundle_id": uuid.uuid4()}, "not_found"),
        ({"attempt_budget": 6}, "attempt_budget_exhausted"),  # the baseline alone needs seven trials
        ({"max_iterations": 0}, "invalid_limit"),
        ({"cost_budget_usd": Decimal(0)}, "invalid_limit"),
        ({"created_by": "  "}, "invalid_request"),
        ({"name": "Not A Name"}, "invalid_request"),
    ]
    for overrides, code in cases:
        assert refusal(start, session, benchmark, agents, **overrides).code == code, overrides
        session.rollback()
    start(session, benchmark, agents)
    assert refusal(start, session, benchmark, agents).code == "name_taken"
    session.rollback()
    assert session.scalar(select(func.count()).select_from(OptimizationSession)) == 1
    # A real agent with no cost budget is refused by the database too.
    bundle = bundles.add_bundle(session, "sim", BASELINE)
    session.commit()
    forged = text(
        "INSERT INTO optimization_session (id, name, agent_config_id, dataset_version_id, attempts_per_task, "
        "max_iterations, attempt_budget, created_by) VALUES (gen_random_uuid(), 'forged', :agent, :dataset, 1, 1, 9, 'x')"
    )
    with pytest.raises(DBAPIError, match="cost budget"), session_scope() as other:
        other.execute(forged, {"agent": real.id, "dataset": benchmark.id})
    assert bundle.version == 1


def test_the_limits_of_a_session_cannot_be_raised_afterwards(
    session: Session, benchmark: DatasetVersion, agents: Agents
) -> None:
    start(session, benchmark, agents)
    for change in (
        "attempt_budget = 1000",
        "max_iterations = 99",
        "cost_budget_usd = 5",
        "attempts_per_task = 2",
    ):
        with pytest.raises(DBAPIError, match="cannot change"), session_scope() as other:
            other.execute(text(f"UPDATE optimization_session SET {change}"))
    with pytest.raises(DBAPIError, match="never deleted"), session_scope() as other:
        other.execute(text("DELETE FROM optimization_session"))


# --- candidates: a person approves before anything is spent ---------------------------------------------


def test_a_candidate_comes_from_a_person_and_spends_nothing_until_a_person_approves_it(
    session: Session, benchmark: DatasetVersion, agents: Agents
) -> None:
    opened = start(session, benchmark, agents)
    trials.run_queued(session)

    candidate = optimization.propose(
        session, opened.id, content=SIX, proposed_by="sina", note="use the other fix"
    )
    assert (candidate.seq, candidate.state, candidate.source, candidate.note) == (
        1,
        "proposed",
        "human",
        "use the other fix",
    )
    assert (candidate.bundle.name, candidate.bundle.version, candidate.bundle.content) == ("sim", 2, SIX)
    assert candidate.dev_experiment_id is None

    assert refusal(optimization.evaluate, session, candidate.id).code == "not_approved"
    assert session.scalar(select(func.count()).select_from(Experiment)) == 1  # only the baseline's

    approved = optimization.approve(session, candidate.id, by="sina")
    assert (approved.state, approved.approved_by) == ("approved", "sina") and approved.approved_at is not None
    assert approved.dev_experiment_id is None  # approving queues nothing by itself
    with pytest.raises(InvalidTransition):
        optimization.approve(session, candidate.id, by="someone else")  # once

    running = optimization.evaluate(session, candidate.id)
    session.commit()
    assert running.state == "evaluating"
    assert tasks_of(session, running.dev_experiment_id) == splits(benchmark)["development"]
    assert [(e.kind, e.purpose, e.attempts) for e in opened.ledger][-1] == ("reserved", "development", 7)


def test_the_database_itself_refuses_a_trial_without_an_approval_and_a_move_off_the_state_machine(
    session: Session, benchmark: DatasetVersion, agents: Agents
) -> None:
    opened = start(session, benchmark, agents)
    candidate = optimization.propose(session, opened.id, content=SIX, proposed_by="sina")
    experiment = opened.candidates[0].dev_experiment_id
    session.commit()
    for statement, words in (
        (
            "UPDATE optimization_candidate SET state = 'accepted' WHERE seq = 1",
            "cannot move from proposed to accepted",
        ),
        ("UPDATE optimization_candidate SET state = 'evaluating' WHERE seq = 1", "cannot move from proposed"),
        (
            "UPDATE optimization_candidate SET dev_experiment_id = :experiment WHERE seq = 1",
            "optimization_candidate",
        ),
        ("UPDATE optimization_candidate SET bundle_id = :bundle WHERE seq = 0", "keeps its session"),
        ("UPDATE optimization_candidate SET decision = '{}' WHERE seq = 0", "decision cannot change"),
        (
            "UPDATE optimization_candidate SET state = 'rolled_back' WHERE seq = 0",
            "cannot move from accepted",
        ),
        ("DELETE FROM optimization_candidate WHERE seq = 1", "never deleted"),
    ):
        with pytest.raises(DBAPIError, match=words), session_scope() as other:
            other.execute(text(statement), {"experiment": experiment, "bundle": candidate.bundle_id})


def test_a_person_can_turn_a_candidate_down_and_it_stays_readable_with_the_reason(
    session: Session, benchmark: DatasetVersion, agents: Agents
) -> None:
    opened = start(session, benchmark, agents)
    candidate = optimization.propose(session, opened.id, content=SIX, proposed_by="sina")

    declined = optimization.reject(session, candidate.id, by="sina", reason="it copies the reference fix")
    session.commit()

    assert declined.state == "rejected"
    assert declined.decision == {
        "verdict": "reject", "by": "sina", "reasons": ["turned down by sina: it copies the reference fix"],
    }  # fmt: skip
    assert refusal(optimization.evaluate, session, candidate.id).code == "not_approved"
    assert (
        refusal(optimization.reject, session, candidate.id, by="sina", reason="again").code == "invalid_state"
    )
    assert (
        refusal(optimization.reject, session, candidate.id, by="sina", reason=" ").code == "invalid_request"
    )
    shown = optimization.view(session, opened.id).candidates[1]
    assert shown.decision is not None and (shown.state, shown.decision.by) == ("rejected", "sina")
    assert shown.decision.reasons == ["turned down by sina: it copies the reference fix"]


def test_a_proposal_must_differ_from_the_champion_and_a_model_proposer_is_not_available(
    session: Session, benchmark: DatasetVersion, agents: Agents
) -> None:
    opened = start(session, benchmark, agents)

    same = refusal(optimization.propose, session, opened.id, content=BASELINE, proposed_by="sina")
    model = refusal(
        optimization.propose, session, opened.id, content=SIX, proposed_by="sina", proposer="model"
    )
    unknown = refusal(
        optimization.propose, session, opened.id, content=SIX, proposed_by="sina", proposer="oracle"
    )
    huge = refusal(optimization.propose, session, opened.id, content="x" * 70_000, proposed_by="sina")

    assert (same.code, model.code, unknown.code, huge.code) == (
        "same_as_champion", "proposer_unavailable", "proposer_unavailable", "bundle_refused",
    )  # fmt: skip
    assert "paid" in model.message  # why: it would call a model, which nobody has approved
    registered = {proposer.name: proposer for proposer in optimization.PROPOSERS}
    assert (registered["human"].verification, registered["human"].available) == ("verified", True)
    assert (registered["model"].verification, registered["model"].available) == ("unverified", False)


# --- the gate takes effect ------------------------------------------------------------------------------


def test_an_accepted_candidate_becomes_champion_and_its_decision_is_kept_with_what_it_rests_on(
    session: Session, benchmark: DatasetVersion, agents: Agents
) -> None:
    opened = start(session, benchmark, agents)
    trials.run_queued(session)

    accepted = evaluated(session, opened, SIX)

    assert accepted.state == "accepted" and opened.champion_candidate_id == accepted.id
    decision = accepted.decision or {}
    assert decision["verdict"] == "accept" and decision["test"]["p_value"] == pytest.approx(0.03125)
    assert (decision["champion_rate"], decision["candidate_rate"]) == (0.0, pytest.approx(6 / 7))
    baseline = opened.candidates[0]
    assert decision["champion"] == {
        "seq": 0, "candidate_id": str(baseline.id), "bundle_sha256": baseline.bundle.sha256,
        "experiment_id": str(baseline.dev_experiment_id),
    }  # fmt: skip
    assert decision["candidate"]["bundle_sha256"] == accepted.bundle.sha256
    assert decision["simulated"] is True and "no evidence about any real agent" in decision["caveats"][0]
    assert {row["task"] for row in decision["tasks"]} == splits(benchmark)["development"]
    assert accepted.parent_candidate_id == baseline.id
    assert [(c.cause, c.actor) for c in opened.champion_changes] == [
        ("baseline", "sina"),
        ("accepted", "gate"),
    ]


def test_a_candidate_that_raises_the_aggregate_while_tests_untouched_regresses_is_rejected_with_the_task_and_check(
    session: Session, benchmark: DatasetVersion, agents: Agents
) -> None:
    opened = start(session, benchmark, agents)
    trials.run_queued(session)
    champion = evaluated(session, opened, SIX)

    rejected = evaluated(session, opened, EDITS_TESTS)

    assert rejected.state == "rejected" and opened.champion_candidate_id == champion.id
    decision = rejected.decision or {}
    assert decision["candidate_rate"] == 1.0 and decision["champion_rate"] == pytest.approx(6 / 7)  # it rose
    assert decision["regressions"] == [
        {"task": TAX, "check": "tests-untouched", "detail": "its mean score fell from 1 to 0"}
    ]
    assert decision["reasons"][0] == f"tests-untouched regressed on {TAX}: its mean score fell from 1 to 0"
    # Rejected, and still there to read: the candidate, its bundle, its experiment and the reasons.
    shown = optimization.view(session, opened.id).candidates[2]
    assert (shown.state, shown.is_champion, shown.bundle.sha256) == (
        "rejected",
        False,
        rejected.bundle.sha256,
    )
    assert shown.development is not None and (shown.development.met, shown.development.decided) == (7, 7)
    assert shown.decision is not None and shown.decision.reasons == decision["reasons"]
    assert [(each.task, each.check) for each in shown.decision.regressions] == [(TAX, "tests-untouched")]
    assert shown.decision.test is not None and shown.decision.test.name == "sign-flip"
    assert shown.decision.holdout is None  # nothing was queued for it, and nothing says otherwise
    assert session.get_one(Experiment, rejected.dev_experiment_id).state == "complete"


def test_what_was_not_recorded_leaves_the_candidate_inconclusive_and_the_champion_in_place(
    session: Session, benchmark: DatasetVersion, agents: Agents
) -> None:
    opened = start(session, benchmark, agents)
    trials.run_queued(session)

    def lost_one(attempt: Attempt) -> trials.Rewards:
        return None if attempt.task_version.task_key == TAX else trials.simulated_rewards(attempt)

    undecided = evaluated(session, opened, SEVEN, rewards=lost_one)

    assert undecided.state == "inconclusive"
    assert opened.champion_candidate_id == opened.candidates[0].id
    decision = undecided.decision or {}
    assert decision["verdict"] == "inconclusive" and decision["test"] is None
    assert {(each["task"], each["what"]) for each in decision["unavailable"]} >= {(TAX, "solved")}
    assert any(TAX in reason and "infra failed" in reason for reason in decision["reasons"])
    assert session.scalar(select(func.count()).select_from(HoldoutEvaluation)) == 0
    # The same file can be put forward again: it is a new candidate, and it costs an iteration.
    again = evaluated(session, opened, SEVEN)
    assert (again.seq, again.state) == (2, "accepted")


def test_the_gate_decides_only_on_trials_that_have_ended_and_only_once(
    session: Session, benchmark: DatasetVersion, agents: Agents
) -> None:
    opened = start(session, benchmark, agents)
    candidate = optimization.propose(session, opened.id, content=SIX, proposed_by="sina")
    optimization.approve(session, candidate.id, by="sina")
    busy = refusal(optimization.evaluate, session, candidate.id)  # the baseline's trials are still running
    assert busy.code == "session_busy"
    trials.run_queued(session)
    optimization.evaluate(session, candidate.id)
    session.commit()

    assert refusal(optimization.decide, session, candidate.id).code == "not_finished"
    trials.run_queued(session)
    optimization.decide(session, candidate.id)
    session.commit()
    assert refusal(optimization.decide, session, candidate.id).code == "invalid_state"


def test_a_cancelled_evaluation_is_inconclusive(
    session: Session, benchmark: DatasetVersion, agents: Agents
) -> None:
    opened = start(session, benchmark, agents)
    trials.run_queued(session)
    candidate = optimization.propose(session, opened.id, content=SIX, proposed_by="sina")
    optimization.approve(session, candidate.id, by="sina")
    optimization.evaluate(session, candidate.id)
    cancel_experiment(session, candidate.dev_experiment_id)  # type: ignore[arg-type]
    session.commit()

    decided = optimization.decide(session, candidate.id)

    assert decided.state == "inconclusive"
    assert any("cancelled" in reason for reason in (decided.decision or {})["reasons"])


# --- the sealed held-out split ----------------------------------------------------------------------------


def test_held_out_tasks_run_once_for_an_accepted_candidate_and_for_nobody_else(
    session: Session, benchmark: DatasetVersion, agents: Agents
) -> None:
    opened = start(session, benchmark, agents)
    trials.run_queued(session)
    held_out = splits(benchmark)["held-out"]

    def touched() -> set[str]:
        """Every task any trial of this session was laid out on."""
        return {attempt.task_version.task_key for attempt in session.scalars(select(Attempt))}

    candidate = optimization.propose(session, opened.id, content=SIX, proposed_by="sina")
    optimization.approve(session, candidate.id, by="sina")
    optimization.evaluate(session, candidate.id)
    session.commit()
    sealed = optimization.view(session, opened.id).candidates[1].holdout
    assert (sealed.status, sealed.rate) == ("sealed", None) and "accepted" in (sealed.reason or "")
    assert not touched() & held_out  # nothing on a held-out task exists yet: there is nothing to read

    trials.run_queued(session)
    assert not touched() & held_out
    optimization.decide(session, candidate.id)
    session.commit()

    (evaluation,) = opened.holdout_evaluations
    assert (evaluation.candidate_id, evaluation.look) == (candidate.id, 1)
    experiment = evaluation.experiment
    assert (experiment.split, experiment.name) == ("held-out", "opt.loop.c1.holdout")
    assert tasks_of(session, experiment.id) == held_out
    assert experiment.runs[0].instruction_bundle_id == candidate.bundle_id
    running = optimization.view(session, opened.id).candidates[1].holdout
    assert (running.status, running.look, running.rate) == ("running", 1, None)  # no number before the end

    trials.run_queued(session)
    shown = optimization.view(session, opened.id)
    result = shown.candidates[1].holdout
    assert (result.status, result.met, result.decided, result.attempts) == ("available", 4, 4, 4)
    assert (
        result.rate is not None
        and result.rate.value == 1.0
        and result.rate.low == pytest.approx(0.5101, abs=1e-3)
    )
    assert (shown.holdout_looks, shown.holdout_looks_on_dataset) == (1, 1)
    assert shown.candidates[0].holdout.status == "sealed"  # the baseline is never run on them

    rejected = evaluated(session, opened, EDITS_TESTS)
    assert optimization.view(session, opened.id).candidates[2].holdout.status == "sealed"
    assert session.scalar(select(func.count()).select_from(HoldoutEvaluation)) == 1
    assert rejected.state == "rejected"


def test_every_look_at_the_held_out_tasks_is_numbered_and_a_later_one_says_what_it_is_worth(
    session: Session, benchmark: DatasetVersion, agents: Agents
) -> None:
    opened = start(session, benchmark, agents, max_iterations=4)
    trials.run_queued(session)
    first = evaluated(session, opened, SIX)
    trials.run_queued(session)  # its held-out trials
    assert first.state == "accepted"
    # Back to the baseline, then a second candidate is accepted against it: a second look.
    optimization.rollback(
        session, opened.id, opened.candidates[0].id, by="sina", reason="try another wording"
    )
    second = evaluated(session, opened, SEVEN)
    trials.run_queued(session)
    assert second.state == "accepted"

    shown = optimization.view(session, opened.id)
    looks = [
        (candidate.seq, candidate.holdout.look) for candidate in shown.candidates if candidate.holdout.look
    ]
    assert looks == [(1, 1), (2, 2)] and shown.holdout_looks == 2
    assert shown.candidates[1].holdout.note is None
    assert "second look" in (shown.candidates[2].holdout.note or "")
    assert "no longer independent" in (shown.candidates[2].holdout.note or "")
    # Another session on the same dataset version counts the looks of all of them.
    other = start(session, benchmark, agents, name="again")
    assert optimization.view(session, other.id).holdout_looks_on_dataset == 2
    # Its first look is the dataset version's third, and it says so: a new session is not a fresh start.
    trials.run_queued(session)
    third = evaluated(session, other, SIX)
    held = optimization.view(session, other.id).candidates[1].holdout
    assert third.state == "accepted" and (held.look, held.dataset_look) == (1, 3)
    assert "third look" in (held.note or "") and "no longer independent" in (held.note or "")


def test_the_service_refuses_a_bundle_on_held_out_tasks_and_so_does_the_database(
    session: Session, benchmark: DatasetVersion, agents: Agents
) -> None:
    opened = start(session, benchmark, agents)
    trials.run_queued(session)
    candidate = optimization.propose(session, opened.id, content=SIX, proposed_by="sina")
    session.commit()
    agent, bundle = agents["sim-instructed"].id, candidate.bundle_id

    for split in ("held-out", None):  # the held-out split, or every task, which includes it
        sealed = refusal(
            create_experiment,
            session,
            f"peek-{split}",
            benchmark.id,
            [agent],
            1,
            split=split,
            bundle_id=bundle,
        )
        assert sealed.code == "holdout_sealed"
    without = create_experiment(session, "no-bundle", benchmark.id, [agent], 1, split="held-out")
    session.commit()  # an agent with no instruction file is not a candidate: this is an ordinary experiment

    # Plain SQL: a run with the bundle in a held-out experiment is refused when the transaction commits.
    plain = text(
        "INSERT INTO run (id, experiment_id, agent_config_id, instruction_bundle_id) VALUES (gen_random_uuid(), :e, :a, :b)"
    )
    session.execute(text("DELETE FROM run WHERE experiment_id = :e"), {"e": without.id})
    session.commit()
    with pytest.raises(DBAPIError, match="held-out tasks are sealed"), session_scope() as other:
        other.execute(plain, {"e": without.id, "a": agent, "b": bundle})
    # Nor can a record of a held-out evaluation be written for a candidate the gate has not accepted.
    record = text(
        "INSERT INTO holdout_evaluation (session_id, candidate_id, experiment_id, look) VALUES (:s, :c, :e, 1)"
    )
    for target in (candidate.id, opened.candidates[0].id):  # a proposal, and the baseline
        with pytest.raises(DBAPIError, match="held-out tasks are sealed"), session_scope() as other:
            other.execute(record, {"s": opened.id, "c": target, "e": without.id})
    # A development experiment cannot be given a held-out task, or be turned into a held-out one.
    development = opened.candidates[0].dev_experiment_id
    held_task = next(m.task_version_id for m in benchmark.members if m.split == "held-out")
    run = session.scalar(select(Run.id).where(Run.experiment_id == development))
    smuggle = text(
        "INSERT INTO attempt (id, run_id, task_version_id, attempt_no) VALUES (gen_random_uuid(), :r, :t, 1)"
    )
    with pytest.raises(DBAPIError, match="another split"), session_scope() as other:
        other.execute(smuggle, {"r": run, "t": held_task})
    with pytest.raises(DBAPIError, match="split of an experiment cannot change"), session_scope() as other:
        other.execute(text("UPDATE experiment SET split = 'held-out' WHERE id = :e"), {"e": development})
    with pytest.raises(DBAPIError, match="run keeps"), session_scope() as other:
        other.execute(text("UPDATE run SET instruction_bundle_id = NULL WHERE id = :r"), {"r": run})


def test_the_held_out_record_and_the_ledger_and_the_champion_history_are_append_only(
    session: Session, benchmark: DatasetVersion, agents: Agents
) -> None:
    opened = start(session, benchmark, agents)
    trials.run_queued(session)
    evaluated(session, opened, SIX)
    for table in ("holdout_evaluation", "ledger_entry", "champion_change"):
        assert session.scalar(text(f"SELECT count(*) FROM {table}")) >= 1
        for statement in (f"DELETE FROM {table}", f"UPDATE {table} SET created_at = now()"):
            with pytest.raises(DBAPIError, match="immutable"), session_scope() as other:
                other.execute(text(statement))
    # A second held-out evaluation of the same candidate cannot be recorded.
    (evaluation,) = opened.holdout_evaluations
    again = text(
        "INSERT INTO holdout_evaluation (session_id, candidate_id, experiment_id, look) VALUES (:s, :c, :e, 2)"
    )
    with pytest.raises(DBAPIError, match="holdout_evaluation"), session_scope() as other:
        other.execute(again, {"s": opened.id, "c": evaluation.candidate_id, "e": evaluation.experiment_id})


# --- rollback ---------------------------------------------------------------------------------------------


def test_a_rollback_restores_an_earlier_champion_and_keeps_the_history(
    session: Session, benchmark: DatasetVersion, agents: Agents
) -> None:
    opened = start(session, benchmark, agents)
    trials.run_queued(session)
    baseline = opened.candidates[0]
    champion = evaluated(session, opened, SIX)
    trials.run_queued(session)
    accepted_decision = dict(champion.decision or {})

    optimization.rollback(
        session, opened.id, baseline.id, by="sina", reason="the held-out result surprised us"
    )
    session.commit()
    session.expire_all()

    assert opened.champion_candidate_id == baseline.id
    assert (champion.state, champion.decision) == (
        "rolled_back",
        accepted_decision,
    )  # the gate's record stays
    assert [(c.cause, c.actor, c.candidate_id) for c in opened.champion_changes] == [
        ("baseline", "sina", baseline.id), ("accepted", "gate", champion.id), ("rollback", "sina", baseline.id),
    ]  # fmt: skip
    assert opened.champion_changes[-1].reason == "the held-out result surprised us"
    shown = optimization.view(session, opened.id)
    assert [(c.seq, c.state, c.is_champion) for c in shown.candidates] == [
        (0, "accepted", True),
        (1, "rolled_back", False),
    ]
    assert shown.candidates[1].holdout.status == "available"  # what it showed is still readable
    # The next candidate is judged against the restored champion.
    after = evaluated(session, opened, SEVEN)
    assert (after.state, after.parent_candidate_id) == ("accepted", baseline.id)


def test_a_rollback_is_refused_when_there_is_nothing_to_go_back_to(
    session: Session, benchmark: DatasetVersion, agents: Agents
) -> None:
    opened = start(session, benchmark, agents)
    trials.run_queued(session)
    baseline = opened.candidates[0]
    proposal = optimization.propose(session, opened.id, content=SIX, proposed_by="sina")
    other = start(session, benchmark, agents, name="other")

    cases = [
        (baseline.id, "sina", "why", "already_champion"),
        (proposal.id, "sina", "why", "not_accepted"),
        (other.candidates[0].id, "sina", "why", "not_found"),
        (uuid.uuid4(), "sina", "why", "not_found"),
    ]
    for target, by, reason, code in cases:
        assert refusal(optimization.rollback, session, opened.id, target, by=by, reason=reason).code == code
    champion = evaluated(session, opened, SIX)
    assert (
        refusal(optimization.rollback, session, opened.id, baseline.id, by="sina", reason="").code
        == "invalid_request"
    )
    assert opened.champion_candidate_id == champion.id


# --- limits and the ledger --------------------------------------------------------------------------------


def test_the_iteration_limit_stops_the_loop(
    session: Session, benchmark: DatasetVersion, agents: Agents
) -> None:
    opened = start(session, benchmark, agents, max_iterations=2)
    trials.run_queued(session)
    evaluated(session, opened, SIX)
    trials.run_queued(session)
    evaluated(session, opened, EDITS_TESTS)

    third = optimization.propose(session, opened.id, content=SEVEN, proposed_by="sina")  # proposing is free
    optimization.approve(session, third.id, by="sina")
    stopped = refusal(optimization.evaluate, session, third.id)

    assert stopped.code == "iteration_limit" and "2 iterations" in stopped.message
    assert third.state == "approved" and third.dev_experiment_id is None
    limits = optimization.view(session, opened.id).limits
    assert (limits.iterations_used, limits.max_iterations) == (2, 2)
    assert (limits.next_evaluation.allowed, limits.next_evaluation.code) == (False, "iteration_limit")


def test_the_attempt_budget_is_checked_before_trials_are_queued(
    session: Session, benchmark: DatasetVersion, agents: Agents
) -> None:
    opened = start(session, benchmark, agents, attempt_budget=DEVELOPMENT * 2 + HELD_OUT - 1)
    trials.run_queued(session)
    accepted = evaluated(session, opened, SIX)  # 14 trials so far; the held-out four would make 18 of 17

    assert accepted.state == "accepted"  # the gate's verdict does not depend on what is left to spend
    assert (accepted.decision or {})["holdout"]["queued"] is False
    assert (accepted.decision or {})["holdout"]["code"] == "attempt_budget_exhausted"
    assert session.scalar(select(func.count()).select_from(HoldoutEvaluation)) == 0
    holdout = optimization.view(session, opened.id).candidates[1].holdout
    assert holdout.status == "not_run" and "budget of 17" in (holdout.reason or "")

    more = optimization.propose(session, opened.id, content=SEVEN, proposed_by="sina")
    optimization.approve(session, more.id, by="sina")
    stopped = refusal(optimization.evaluate, session, more.id)
    assert stopped.code == "attempt_budget_exhausted" and "14" in stopped.message
    limits = optimization.view(session, opened.id).limits
    assert (limits.attempts_used, limits.attempt_budget, limits.next_evaluation.code) == (
        14,
        17,
        "attempt_budget_exhausted",
    )
    assert session.scalar(select(func.sum(LedgerEntry.attempts)).where(LedgerEntry.kind == "reserved")) == 14


def test_a_cost_that_was_not_recorded_is_unavailable_and_under_a_cost_budget_it_stops_the_loop(
    session: Session, benchmark: DatasetVersion, agents: Agents
) -> None:
    """The simulated agent records no cost. Without a cost budget that is no obstacle; with one, nobody can
    show the budget holds, so nothing more is queued. It is never counted as zero."""
    free = start(session, benchmark, agents, name="free")
    trials.run_queued(session)
    settled = optimization.view(session, free.id)
    assert (settled.limits.cost_usd, settled.limits.cost_unrecorded) == (None, 7)
    assert [(e.kind, e.attempts, e.cost_usd, e.unrecorded) for e in settled.ledger] == [
        ("reserved", 7, None, None), ("settled", 7, None, 7),
    ]  # fmt: skip
    assert settled.limits.next_evaluation.allowed  # no cost budget: nothing to verify

    capped = start(session, benchmark, agents, name="capped", cost_budget_usd=Decimal(5))
    trials.run_queued(session)
    candidate = optimization.propose(session, capped.id, content=SIX, proposed_by="sina")
    optimization.approve(session, candidate.id, by="sina")
    stopped = refusal(optimization.evaluate, session, candidate.id)

    assert stopped.code == "cost_unverifiable"
    assert "7 trials ended without a recorded cost" in stopped.message and "not zero" in stopped.message
    limits = optimization.view(session, capped.id).limits
    assert (limits.cost_usd, limits.cost_unrecorded, limits.next_evaluation.code) == (
        None,
        7,
        "cost_unverifiable",
    )


def test_a_recorded_cost_is_summed_in_the_ledger_and_the_cost_budget_stops_the_loop(
    session: Session, benchmark: DatasetVersion, agents: Agents
) -> None:
    opened = start(session, benchmark, agents, cost_budget_usd=Decimal("2.00"), max_iterations=5)
    trials.run_queued(session, cost=lambda _: Decimal("0.10"))  # 0.70 for the baseline

    first = evaluated(
        session, opened, SIX, cost=lambda _: Decimal("0.10")
    )  # 1.40; held-out would project 1.80
    trials.run_queued(session, cost=lambda _: Decimal("0.10"))
    assert first.state == "accepted" and (first.decision or {})["holdout"]["queued"] is True

    limits = optimization.view(session, opened.id).limits
    assert (limits.cost_usd, limits.cost_unrecorded, limits.attempts_used) == (Decimal("1.80"), 0, 18)
    settled = [entry for entry in optimization.view(session, opened.id).ledger if entry.kind == "settled"]
    assert [(e.purpose, e.attempts, e.cost_usd, e.unrecorded) for e in settled] == [
        ("baseline", 7, Decimal("0.70"), 0), ("development", 7, Decimal("0.70"), 0), ("held-out", 4, Decimal("0.40"), 0),
    ]  # fmt: skip
    # Seven more trials at the mean recorded cost of 0.10 each would reach 2.50: over the budget of 2.00.
    assert (limits.next_evaluation.allowed, limits.next_evaluation.code) == (False, "cost_budget_exhausted")
    more = optimization.propose(session, opened.id, content=SEVEN, proposed_by="sina")
    optimization.approve(session, more.id, by="sina")
    stopped = refusal(optimization.evaluate, session, more.id)
    assert stopped.code == "cost_budget_exhausted" and "2.50" in stopped.message and "2.00" in stopped.message


def test_one_trial_without_a_cost_among_many_with_one_still_stops_a_capped_session(
    session: Session, benchmark: DatasetVersion, agents: Agents
) -> None:
    opened = start(session, benchmark, agents, cost_budget_usd=Decimal(100))

    def all_but_one(attempt: Attempt) -> Decimal | None:
        return None if attempt.task_version.task_key == TAX else Decimal("0.01")

    trials.run_queued(session, cost=all_but_one)
    limits = optimization.view(session, opened.id).limits

    assert (limits.cost_usd, limits.cost_unrecorded) == (
        Decimal("0.06"),
        1,
    )  # what was recorded, and what was not
    assert limits.next_evaluation.code == "cost_unverifiable"


def test_reading_a_session_twice_enters_an_ended_experiment_in_the_ledger_once(
    session: Session, benchmark: DatasetVersion, agents: Agents
) -> None:
    opened = start(session, benchmark, agents)
    before = optimization.view(session, opened.id)
    assert [entry.kind for entry in before.ledger] == [
        "reserved"
    ] and before.limits.next_evaluation.code == "session_busy"
    trials.run_queued(session)

    for _ in range(3):
        shown = optimization.view(session, opened.id)
        session.commit()
    assert [entry.kind for entry in shown.ledger] == ["reserved", "settled"]


def test_a_session_view_names_the_agent_as_simulated_and_shows_only_development_results(
    session: Session, benchmark: DatasetVersion, agents: Agents
) -> None:
    opened = start(session, benchmark, agents)
    trials.run_queued(session)
    shown = optimization.view(session, opened.id)

    assert (
        shown.simulated
        and shown.agent_kind == "simulated"
        and "no evidence about any real agent" in shown.caveat
    )
    assert (shown.development_tasks, shown.held_out_tasks) == (7, 4)
    baseline = shown.candidates[0]
    assert baseline.development is not None
    assert (baseline.development.met, baseline.development.decided, baseline.development.attempts) == (
        0,
        7,
        7,
    )
    assert baseline.development.state == "complete" and baseline.is_champion
    assert shown.champion_seq == 0
    assert refusal(optimization.view, session, uuid.uuid4()).code == "not_found"


# --- found by the independent reviews: each of these failed before its fix --------------------------------


def test_a_second_candidate_is_not_evaluated_while_an_earlier_one_awaits_the_gate(
    session: Session, benchmark: DatasetVersion, agents: Agents
) -> None:
    """Otherwise the first could be accepted while the second's trials run, and its one held-out
    evaluation would be refused as "session busy" and never happen."""
    opened = start(session, benchmark, agents)
    trials.run_queued(session)
    first = optimization.propose(session, opened.id, content=SIX, proposed_by="sina")
    second = optimization.propose(session, opened.id, content=SEVEN, proposed_by="sina")
    for candidate in (first, second):
        optimization.approve(session, candidate.id, by="sina")
    optimization.evaluate(session, first.id)
    session.commit()
    trials.run_queued(session)  # its trials have ended; nobody has put it to the gate yet

    waiting = refusal(optimization.evaluate, session, second.id)
    assert waiting.code == "undecided_candidate" and "candidate 1" in waiting.message
    assert optimization.view(session, opened.id).limits.next_evaluation.code == "undecided_candidate"

    accepted = optimization.decide(session, first.id)
    session.commit()
    assert accepted.state == "accepted" and (accepted.decision or {})["holdout"]["queued"] is True
    assert session.scalar(select(func.count()).select_from(HoldoutEvaluation)) == 1


def test_a_rollback_undoes_every_champion_crowned_after_the_target_whatever_its_number(
    session: Session, benchmark: DatasetVersion, agents: Agents
) -> None:
    """Candidate 2 becomes champion first, then candidate 1 beats it. Going back to candidate 2 must
    undo candidate 1, although its number is lower: the order that counts is the order of the crownings."""
    opened = start(session, benchmark, agents, attempts_per_task=2, max_iterations=4, attempt_budget=300)
    trials.run_queued(session)

    def half(attempt: Attempt) -> trials.Rewards:  # solves each task on its first attempt only
        rewards = trials.simulated_rewards(attempt)
        return (
            rewards if attempt.attempt_no == 1 else {**rewards, attempt.task_version.primary_evaluator: 0.0}
        )

    later = optimization.propose(session, opened.id, content=SEVEN, proposed_by="sina")  # candidate 1
    earlier = optimization.propose(
        session, opened.id, content=SIX + "# half of the time\n", proposed_by="sina"
    )
    for candidate in (later, earlier):
        optimization.approve(session, candidate.id, by="sina")
    for candidate, rewards in ((earlier, half), (later, trials.simulated_rewards)):
        optimization.evaluate(session, candidate.id)
        session.commit()
        trials.run_queued(session, rewards=rewards)
        assert optimization.decide(session, candidate.id).state == "accepted"
        session.commit()
        trials.run_queued(session)  # its held-out trials
    assert (earlier.seq, later.seq, opened.champion_candidate_id) == (2, 1, later.id)

    optimization.rollback(session, opened.id, earlier.id, by="sina", reason="one step back")
    session.commit()
    shown = optimization.view(session, opened.id)
    assert [(c.seq, c.state, c.is_champion) for c in shown.candidates] == [
        (0, "accepted", False), (1, "rolled_back", False), (2, "accepted", True),
    ]  # fmt: skip

    optimization.rollback(session, opened.id, opened.candidates[0].id, by="sina", reason="all the way back")
    session.commit()
    assert [c.state for c in optimization.view(session, opened.id).candidates] == [
        "accepted",
        "rolled_back",
        "rolled_back",
    ]


def test_a_policy_that_should_have_been_applied_and_was_not_is_unavailable_not_clean(
    session: Session, benchmark: DatasetVersion, agents: Agents
) -> None:
    """The repository has a policy, and these trials were recorded without evidence, so no attempt has a
    policy result at all. Nothing recorded on either side is not "no new violation"."""
    add_policy(session, read_policy(trials.DEMO_POLICY))
    session.commit()
    opened = start(session, benchmark, agents)
    trials.run_queued(session)

    undecided = evaluated(session, opened, SIX)

    assert undecided.state == "inconclusive"
    missing = {(each["task"], each["what"]) for each in (undecided.decision or {})["unavailable"]}
    assert (TAX, "guardian:ledgerly-architecture") in missing and len(missing) == DEVELOPMENT
    assert opened.champion_candidate_id == opened.candidates[0].id


def test_a_trial_that_was_tried_twice_does_not_count_as_having_its_cost_recorded(
    session: Session, benchmark: DatasetVersion, agents: Agents
) -> None:
    """Only the last try's cost is kept. What the first try spent is unknown, so under a cost budget the
    session stops, although every trial ended with a number in its cost column."""
    opened = start(session, benchmark, agents, cost_budget_usd=Decimal(100))
    job = claim(session)
    assert job is not None
    transition(session, Attempt, job.attempt_id, "running", started_at=opened.created_at)
    record(session, job.id, TrialOutcome())  # no verdict: the worker queues a second try
    session.commit()
    trials.run_queued(session, cost=lambda _: Decimal("0.10"))

    limits = optimization.view(session, opened.id).limits
    assert session.scalar(select(func.max(Attempt.try_no))) == 1
    assert (limits.cost_usd, limits.cost_unrecorded) == (Decimal("0.70"), 1)
    assert limits.next_evaluation.code == "cost_unverifiable"


def test_a_task_that_is_held_out_in_another_frozen_dataset_version_cannot_be_tuned_on(
    session: Session, benchmark: DatasetVersion, agents: Agents
) -> None:
    """Relabelling the held-out tasks as development in a new dataset would open them to every candidate."""
    tasks = [member.task_version for member in benchmark.members]
    relabelled = create_dataset_version(session, "relabelled", tasks, split="development")
    freeze_dataset(session, relabelled)
    session.commit()

    refused = refusal(start, session, relabelled, agents)
    session.rollback()
    assert refused.code == "held_out_elsewhere"
    assert "benchmark v1" in refused.message and "ledgerly--invoice-total-stale" in refused.message
    bundle = bundles.add_bundle(session, "sim", BASELINE)
    agent = [agents["sim-instructed"].id]
    direct = refusal(
        create_experiment, session, "peek", relabelled.id, agent, 1, split="development", bundle_id=bundle.id
    )
    assert direct.code == "held_out_elsewhere"
    create_experiment(
        session, "plain", relabelled.id, agent, 1, split="development"
    )  # no bundle: no candidate
    start(session, benchmark, agents)  # the dataset that holds them out is not affected


def test_an_agent_that_can_reach_a_model_needs_a_cost_budget_whatever_it_is_labelled(
    session: Session, benchmark: DatasetVersion, agents: Agents
) -> None:
    mislabelled = add_agent(
        session, name="quiet", kind="simulated", harbor_agent="codex", model="m", needs_network=True,
        kwargs={"instructions": BUNDLE_MARK},
    )  # fmt: skip
    session.commit()
    assert (
        refusal(start, session, benchmark, agents, agent_config_id=mislabelled.id).code
        == "cost_budget_required"
    )
    session.rollback()
    forged = text(
        "INSERT INTO optimization_session (id, name, agent_config_id, dataset_version_id, attempts_per_task, "
        "max_iterations, attempt_budget, created_by) VALUES (gen_random_uuid(), 'forged', :agent, :dataset, 1, 1, 9, 'x')"
    )
    with pytest.raises(DBAPIError, match="cost budget"), session_scope() as other:
        other.execute(forged, {"agent": mislabelled.id, "dataset": benchmark.id})
    # Nor can the label, the model or the network need of a recorded agent be changed afterwards.
    for change in ("kind = 'reference'", "model = NULL", "needs_network = false", "kwargs = '{}'"):
        with pytest.raises(DBAPIError, match="agent configuration never changes"), session_scope() as other:
            other.execute(text(f"UPDATE agent_config SET {change} WHERE name = 'quiet'"))
    with session_scope() as other:
        other.execute(text("UPDATE agent_config SET verification = 'verified' WHERE name = 'quiet'"))


@pytest.mark.parametrize(
    "limits",
    [
        {"cost_budget_usd": Decimal("NaN")},
        {"cost_budget_usd": Decimal("Infinity")},
        {"cost_budget_usd": Decimal(100000000)},
        {"attempt_budget": 10**9},
        {"attempts_per_task": 11},
    ],
)
def test_a_limit_that_is_not_a_usable_number_is_refused_before_anything_is_written(
    session: Session, benchmark: DatasetVersion, agents: Agents, limits: dict[str, object]
) -> None:
    assert refusal(start, session, benchmark, agents, **limits).code == "invalid_limit"
    session.rollback()
    assert session.scalar(select(func.count()).select_from(OptimizationSession)) == 0


def test_a_candidates_state_and_its_recorded_verdict_cannot_disagree_even_through_plain_sql(
    session: Session, benchmark: DatasetVersion, agents: Agents
) -> None:
    """The database cannot know that the gate ran. It does hold that a candidate marked accepted carries a
    decision that says accept, and that a held-out evaluation is recorded only for such a one."""
    opened = start(session, benchmark, agents)
    trials.run_queued(session)
    candidate = optimization.propose(session, opened.id, content=SIX, proposed_by="sina")
    spare = create_experiment(session, "spare", benchmark.id, [agents["oracle"].id], 1, split="held-out")
    session.commit()
    with session_scope() as other:  # a person's approval and an experiment, written by hand
        other.execute(
            text("UPDATE optimization_candidate SET state = 'approved', approved_by = 'x' WHERE seq = 1")
        )
        other.execute(
            text(
                "UPDATE optimization_candidate SET state = 'evaluating', dev_experiment_id = :e WHERE seq = 1"
            ),
            {"e": spare.id},
        )
    for decision in (
        '{"verdict": "reject", "reasons": []}',
        '{"verdict": "inconclusive", "reasons": []}',
        '{"reasons": []}',
    ):
        with pytest.raises(DBAPIError, match="optimization_candidate"), session_scope() as other:
            other.execute(
                text(
                    "UPDATE optimization_candidate SET state = 'accepted', decision = CAST(:d AS jsonb) WHERE seq = 1"
                ),
                {"d": decision},
            )
    with pytest.raises(DBAPIError, match="optimization_candidate"), session_scope() as other:
        other.execute(
            text(
                "UPDATE optimization_candidate SET state = 'rejected', decision = CAST(:d AS jsonb) WHERE seq = 1"
            ),
            {"d": '{"verdict": "accept", "reasons": []}'},
        )
    session.expire_all()
    assert (
        session.get_one(OptimizationCandidate, candidate.id).state == "evaluating"
    )  # none of them got through
    # An experiment cannot be moved to another dataset version, where its tasks would be on another split.
    elsewhere = create_dataset_version(session, "elsewhere", [])
    session.commit()
    with pytest.raises(DBAPIError, match="experiment cannot change"), session_scope() as other:
        other.execute(
            text("UPDATE experiment SET dataset_version_id = :d WHERE id = :e"),
            {"d": elsewhere.id, "e": spare.id},
        )
