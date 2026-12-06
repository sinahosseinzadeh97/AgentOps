"""`aes judge`, `aes consent`, `aes agent` and `aes audit`: the same services the API calls."""

from __future__ import annotations

import argparse
import json
import uuid
from dataclasses import asdict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from agenteval import consent, judges, judging, rubrics
from agenteval.agents import register_agent
from agenteval.db import session_scope
from agenteval.experiments import ExperimentError
from agenteval.metrics import GRADED_STATE
from agenteval.models import AgentConfig, Attempt, AuditEntry, Consent, Experiment, Run

COMMANDS = ("judge", "consent", "agent", "audit")


def register(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    judge = commands.add_parser("judge", help="ask judges, measure their requests, override a result")
    judge = judge.add_subparsers(dest="action", required=True)
    judge.add_parser("list", help="the registered judges and the recorded rubrics")
    for action, text in (
        ("run", "ask one judge about every graded attempt of an experiment"),
        ("dry-run", "build every request a judge would be given, record its size, send nothing"),
    ):
        asking = judge.add_parser(action, help=text)
        asking.add_argument("experiment", help="the experiment's name")
        asking.add_argument("--judge", required=True)
        asking.add_argument("--by", required=True)
    judge.add_parser("show", help="every assessment and override of one attempt").add_argument(
        "attempt", type=uuid.UUID
    )
    overriding = judge.add_parser("override", help="record a person's ruling on one judged check")
    overriding.add_argument("attempt", type=uuid.UUID)
    overriding.add_argument("check", choices=rubrics.CHECKS)
    overriding.add_argument("score", type=float)
    overriding.add_argument("--by", required=True)
    overriding.add_argument("--reason", required=True)

    allowing = commands.add_parser("consent", help="allow or stop sending a class of data to a provider")
    allowing = allowing.add_subparsers(dest="action", required=True)
    allowing.add_parser("list", help="every consent, with whether it is in force")
    granting = allowing.add_parser("grant", help="allow one class of data to go to one provider")
    granting.add_argument("provider")
    granting.add_argument("data_class", choices=consent.DATA_CLASSES)
    granting.add_argument("--by", required=True)
    granting.add_argument("--note", default="")
    revoking = allowing.add_parser("revoke", help="take a consent back")
    revoking.add_argument("consent", type=uuid.UUID)
    revoking.add_argument("--by", required=True)

    agent = commands.add_parser("agent", help="the agent registry").add_subparsers(
        dest="action", required=True
    )
    agent.add_parser("list", help="every agent: kind, verification, configuration hash, trials run here")
    adding = agent.add_parser("add", help="record a model-backed agent as unverified; nothing runs")
    adding.add_argument("name")
    adding.add_argument("--harbor-agent", required=True, help="one of Harbor's own agents, such as codex")
    adding.add_argument("--model", required=True)
    adding.add_argument("--provider", required=True)
    adding.add_argument("--credential-env", required=True, help="the NAME of the variable, never its value")
    adding.add_argument("--version", help="the release of the agent's tool to install in every trial")
    adding.add_argument("--by", required=True)

    commands.add_parser("audit", help="what people decided, newest first").add_argument(
        "--limit", type=int, default=50
    )


def _experiment(session: Session, name: str) -> Experiment:
    found = session.scalar(select(Experiment).where(Experiment.name == name))
    if found is None:
        raise ExperimentError("not_found", f"no experiment is named {name!r}")
    return found


def _show(session: Session, attempt_id: uuid.UUID) -> None:
    for each in judging.view(session, attempt_id):
        combined = each.combined
        reads = (
            f"{combined.score} ({combined.source})"
            if combined.score is not None
            else f"unavailable: {combined.reason}"
        )
        print(f"{each.check_id}: {reads}" + ("  [judges disagree]" if combined.disagreement else ""))
        for row in each.assessments:
            said = (
                row.score if row.status == judging.SCORED else f"unavailable, {row.reason_code}: {row.reason}"
            )
            print(f"  {row.judge} ({row.judge_kind}, rubric v{row.rubric.version}): {said}")
        for ruling in each.overrides:
            print(f"  override by {ruling.actor}: {ruling.score} ({ruling.reason})")


def _judge(session: Session, args: argparse.Namespace) -> None:
    match args.action:
        case "list":
            for judge in judges.REGISTRY.values():
                names = f", credential in {judge.credential_env}" if judge.credential_env else ""
                print(f"judge {judge.name} ({judge.kind}, {judge.verification}{names})")
            for check, rubric in sorted(rubrics.newest(session).items()):
                shown = "blinded" if rubrics.blinded(rubric.content) else "unblinded"
                print(
                    f"rubric {check} v{rubric.version} ({shown}; reads {', '.join(rubric.content['inputs'])})"
                )
        case "run":
            made = judging.judge_experiment(
                session, _experiment(session, args.experiment).id, args.judge, args.by
            )
            print(
                f"{made.judge}: {made.attempts} attempts, {made.scored} scored, {made.unavailable} unavailable"
            )
            for reason, count in made.reasons.items():
                print(f"  {reason}: {count}")
        case "dry-run":
            measured = judging.dry_run(session, _experiment(session, args.experiment).id, args.judge, args.by)
            print(json.dumps({**asdict(measured), "sent": 0}, indent=1))
        case "show":
            _show(session, args.attempt)
        case _:
            judging.override(session, args.attempt, args.check, args.score, args.reason, args.by)
            _show(session, args.attempt)


def _consent(session: Session, args: argparse.Namespace) -> None:
    match args.action:
        case "grant":
            made = consent.grant(session, args.provider, args.data_class, args.by, args.note)
            print(
                f"consent {made.id}: {made.data_class} may be sent to {made.provider} (granted by {made.granted_by})"
            )
        case "revoke":
            ended = consent.revoke(session, args.consent, args.by)
            print(f"consent {ended.id} revoked by {ended.revoked_by}: {ended.data_class} to {ended.provider}")
        case _:
            for row in session.scalars(select(Consent).order_by(Consent.granted_at.desc())):
                state = "in force" if row.revoked_at is None else f"revoked by {row.revoked_by}"
                print(f"{row.id}  {row.provider}  {row.data_class}  granted by {row.granted_by}  {state}")


def _pin(agent: AgentConfig) -> str:
    """Never "latest": an agent without a pinned version installs whatever is newest on the day."""
    version = agent.kwargs.get("version")
    return f"version {version}" if version else "version not pinned"


def _agent(session: Session, args: argparse.Namespace) -> None:
    if args.action == "add":
        made = register_agent(
            session, name=args.name, harbor_agent=args.harbor_agent, model=args.model, provider=args.provider,
            credential_env=args.credential_env, registered_by=args.by, version=args.version,
        )  # fmt: skip
        print(
            f"agent {made.name} ({made.kind}, {made.verification}), credential in {made.credential_env}, "
            f"{_pin(made)}"
        )
        return
    finished = dict(
        session.execute(
            select(Run.agent_config_id, func.count())
            .join(Attempt, Attempt.run_id == Run.id)
            .where(Attempt.state == GRADED_STATE)
            .group_by(Run.agent_config_id)
        ).all()
    )
    for agent in session.scalars(select(AgentConfig).order_by(AgentConfig.name)):
        print(
            f"{agent.name}  {agent.kind}  {agent.verification}  {agent.config_hash[:12]}  "
            f"{finished.get(agent.id, 0)} graded trial(s) here"
            + (f"  {_pin(agent)}" if agent.kind == "real" else "")
        )


def run(args: argparse.Namespace) -> int:
    with session_scope() as session:
        match args.command:
            case "judge":
                _judge(session, args)
            case "consent":
                _consent(session, args)
            case "agent":
                _agent(session, args)
            case _:
                for entry in session.scalars(
                    select(AuditEntry).order_by(AuditEntry.id.desc()).limit(args.limit)
                ):
                    detail = json.dumps(entry.detail, sort_keys=True)
                    print(
                        f"{entry.at:%Y-%m-%d %H:%M:%S}  {entry.actor}  {entry.action}  {entry.subject}  {detail}"
                    )
    return 0
