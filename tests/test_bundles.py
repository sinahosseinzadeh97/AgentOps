"""Instruction bundles: the instruction file a run is given, stored as bounded, hashed, immutable data,
and the simulated agent whose behaviour that file decides.

The file is untrusted text. Nothing on the host parses or runs it: the one program that reads its
directives runs inside the trial container, and is tested here as a function.
"""

import hashlib
import math
import time
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from agenteval import bundles
from agenteval.agents import BUNDLE_MARK, INSTRUCTED, takes_instructions
from agenteval.config import get_settings
from agenteval.db import session_scope
from agenteval.experiments import ExperimentError, create_experiment
from agenteval.harbor import HarborRunner
from agenteval.models import AgentConfig, DatasetVersion
from agenteval.worker import build_spec, write_instructions
from harbor_ext import instructed_decide as decide

HOSTILE = (
    "sim: default = alt-fix\n{0} {{x}} $(touch /tmp/aes-marker) `id` %s ${HOME} <script>\n\tنیم‌فاصله ✓\n"
)


def refused(content: str, name: str = "sim") -> str:
    with pytest.raises(ExperimentError) as error, session_scope() as session:
        bundles.add_bundle(session, name, content)
    assert error.value.code == "bundle_refused"
    return error.value.message


# --- stored as data -----------------------------------------------------------------------------------


def test_a_bundle_is_its_content_byte_for_byte_under_the_hash_of_that_content(session: Session) -> None:
    stored = bundles.add_bundle(session, "sim", HOSTILE)
    session.commit()
    session.expire_all()

    assert stored.content == HOSTILE  # nothing was formatted, expanded, stripped or normalised
    assert stored.sha256 == hashlib.sha256(HOSTILE.encode()).hexdigest()
    assert (stored.name, stored.version, stored.size_bytes) == ("sim", 1, len(HOSTILE.encode()))
    assert not Path("/tmp/aes-marker").exists()


def test_a_change_is_a_new_version_and_the_same_content_is_the_same_version(session: Session) -> None:
    first = bundles.add_bundle(session, "sim", "sim: default = wrong-fix\n")
    again = bundles.add_bundle(session, "sim", "sim: default = wrong-fix\n")
    second = bundles.add_bundle(session, "sim", "sim: default = alt-fix\n")
    back = bundles.add_bundle(session, "sim", "sim: default = wrong-fix\n")
    other = bundles.add_bundle(session, "other", "sim: default = wrong-fix\n")

    assert again.id == first.id
    assert [each.version for each in (first, second, back, other)] == [1, 2, 3, 1]
    assert back.sha256 == first.sha256 and back.id != first.id  # going back is a new version too


def test_a_bundle_never_changes_even_through_plain_sql(session: Session) -> None:
    stored = bundles.add_bundle(session, "sim", "sim: default = wrong-fix\n")
    session.commit()
    for statement in (
        "UPDATE instruction_bundle SET content = 'sim: default = alt-fix'",
        "UPDATE instruction_bundle SET version = 9",
        "DELETE FROM instruction_bundle",
    ):
        with pytest.raises(DBAPIError, match="immutable"), session_scope() as other:
            other.execute(text(statement))
    # A row whose hash is not the hash of its content cannot be written at all.
    forged = (
        "INSERT INTO instruction_bundle (id, name, version, content, sha256, size_bytes) "
        "VALUES (gen_random_uuid(), 'forged', 1, 'one text', :sha, 8)"
    )
    with pytest.raises(DBAPIError, match="instruction_bundle"), session_scope() as other:
        other.execute(text(forged), {"sha": stored.sha256})


def test_an_instruction_file_is_bounded_and_one_that_cannot_be_stored_is_refused(session: Session) -> None:
    assert "empty" in refused("")
    assert "65536 bytes" in refused("x" * (bundles.MAX_BYTES + 1))
    assert "65536 bytes" in refused("é" * 40_000)  # bytes are counted, not characters
    assert "NUL" in refused("sim: default = alt-fix\x00")
    assert "UTF-8" in refused("half a pair \ud83d")
    for name in ("", "Sim", "../sim", "a" * 81, "-sim", "sim name"):
        assert "name" in refused("ok\n", name)
    largest = bundles.add_bundle(session, "sim", "x" * bundles.MAX_BYTES)
    assert largest.size_bytes == bundles.MAX_BYTES


def test_a_file_from_disk_is_read_up_to_the_bound_and_no_further(tmp_path: Path) -> None:
    good, big, binary = tmp_path / "good.md", tmp_path / "big.md", tmp_path / "binary.md"
    good.write_text(HOSTILE)
    big.write_bytes(b"x" * (bundles.MAX_BYTES + 1))
    binary.write_bytes(b"\xff\xfe not text")

    assert bundles.read_file(good) == HOSTILE
    for path, words in ((big, "65536 bytes"), (binary, "UTF-8"), (tmp_path / "missing.md", "read")):
        with pytest.raises(ExperimentError, match=words):
            bundles.read_file(path)
    with pytest.raises(ExperimentError, match="read"):
        bundles.read_file(tmp_path)


def test_checking_a_file_twice_as_large_takes_about_twice_as_long() -> None:
    def seconds(size: int) -> float:
        content = ("sim: default = alt-fix\n" + "=" * 57 + "\n") * (size // 81)
        best = math.inf
        for _ in range(5):
            start = time.perf_counter()
            for _ in range(200):
                bundles.encode(content)
                hashlib.sha256(content.encode()).hexdigest()
            best = min(best, time.perf_counter() - start)
        return best

    assert seconds(bundles.MAX_BYTES) < 3 * seconds(bundles.MAX_BYTES // 2)


# --- how it reaches a trial ---------------------------------------------------------------------------


def test_a_run_records_the_bundle_it_was_given_and_the_worker_hands_harbor_that_exact_file(
    session: Session, frozen: DatasetVersion, agents: dict[str, AgentConfig]
) -> None:
    stored = bundles.add_bundle(session, "sim", HOSTILE)
    agent = agents["sim-instructed"]
    assert takes_instructions(agent) and not takes_instructions(agents["oracle"])
    experiment = create_experiment(
        session, "with-bundle", frozen.id, [agent.id], 1, split="development", bundle_id=stored.id
    )
    (run,) = experiment.runs
    (attempt,) = run.attempts
    assert run.instruction_bundle_id == stored.id

    settings = get_settings()
    written = write_instructions(settings, attempt, try_no=0)
    assert written is not None and written.read_bytes() == HOSTILE.encode()
    assert written.parent == settings.jobs_dir  # a folder no container mounts
    spec = build_spec(attempt, 0, written)
    assert spec.agent == INSTRUCTED and spec.agent_kwargs["instructions"] == str(written)
    assert spec.agent_kwargs["controls"].endswith("controls/controls.json")
    command = HarborRunner(settings).command(spec)
    assert f"instructions={written}" in command and not any(BUNDLE_MARK in part for part in command)


def test_an_agent_that_takes_instructions_runs_without_any_when_its_run_has_no_bundle(
    session: Session, frozen: DatasetVersion, agents: dict[str, AgentConfig]
) -> None:
    experiment = create_experiment(session, "no-bundle", frozen.id, [agents["sim-instructed"].id], 1)
    (attempt,) = experiment.runs[0].attempts

    assert write_instructions(get_settings(), attempt, try_no=0) is None
    spec = build_spec(attempt, 0, None)
    assert "instructions" not in spec.agent_kwargs
    assert not any(part.startswith("instructions=") for part in HarborRunner(get_settings()).command(spec))


def test_a_bundle_is_refused_for_an_agent_that_would_never_read_it(
    session: Session, frozen: DatasetVersion, agents: dict[str, AgentConfig]
) -> None:
    stored = bundles.add_bundle(session, "sim", HOSTILE)
    with pytest.raises(ExperimentError) as error:
        create_experiment(
            session, "ignored", frozen.id, [agents["oracle"].id], 1, split="development", bundle_id=stored.id
        )
    assert error.value.code == "agent_takes_no_instructions"


# --- the simulated agent's directives, as the program in the container reads them ---------------------


def test_a_tasks_own_line_wins_over_the_default_and_the_last_line_of_each_wins() -> None:
    instructions = (
        "# How to work in this repository\n"
        "Run the tests before you finish.\n"
        "sim: default = wrong-fix\n"
        "sim: ledgerly--tax-rounding-half-up = regression\n"
        "  sim:   ledgerly--tax-rounding-half-up   =   alt-fix  \n"
        "sim: default = none\n"
    )
    assert decide.choose(instructions, "ledgerly--tax-rounding-half-up") == "alt-fix"
    assert decide.choose(instructions, "ledgerly--csv-memo-comma") == "none"
    assert decide.choose("Be careful.\n", "ledgerly--csv-memo-comma") is None
    assert decide.choose("", "any-task") is None


@pytest.mark.parametrize(
    "line",
    [
        "sim: default = ../../etc/passwd",
        "sim: default = alt-fix; rm -rf /",
        "sim: default = $(id)",
        "sim: default = alt fix",
        "sim: default = " + "a" * 101,
        "sim: default =",
        "sim: default alt-fix",
        "sim: = alt-fix",
        "SIM: default = alt-fix",
        "prefix sim: default = alt-fix",
    ],
)
def test_a_line_that_is_not_exactly_a_directive_is_ignored(line: str) -> None:
    assert decide.choose(line + "\n", "task") is None


def test_reading_directives_from_a_file_twice_as_large_takes_about_twice_as_long() -> None:
    """Also on the inputs built to be slow: one long line, many directives, many near-directives.

    Each shape is sized so that the smaller run takes milliseconds: a faster one measures the machine.
    """

    def seconds(build: object, size: int) -> float:
        content = build(size)  # type: ignore[operator]
        best = math.inf
        for _ in range(5):
            start = time.perf_counter()
            decide.choose(content, "task")
            best = min(best, time.perf_counter() - start)
        return best

    shapes = (
        (lambda size: "sim: default = " + "a" * size, 20_000_000),
        (lambda size: "sim: task = alt-fix\n" * (size // 20), 1_000_000),
        (lambda size: "sim: " + "=" * size, 20_000_000),
        (lambda size: ("sim:" + " " * 50 + "\n") * (size // 55), 4_000_000),
        (lambda size: "\n" * size, 1_000_000),
    )
    for build, size in shapes:
        assert seconds(build, 2 * size) < 3 * seconds(build, size)


def test_the_program_reads_no_more_than_the_bound_and_applies_only_a_patch_that_is_there(
    tmp_path: Path,
) -> None:
    patches = tmp_path / "patches"
    patches.mkdir()
    (patches / "alt-fix.patch").write_text("not a real patch")
    instructions = tmp_path / "instructions.md"

    instructions.write_text("sim: default = wrong-fix\n")  # no such patch among the task's controls
    assert decide.plan("task", instructions, patches) == (None, "no patch named 'wrong-fix' for this task")
    instructions.write_text("sim: default = none\n")
    assert decide.plan("task", instructions, patches) == (None, "the instructions name no change")
    instructions.write_text("Work carefully.\n")
    assert decide.plan("task", instructions, patches) == (
        None,
        "the instructions have no directive for this task",
    )
    assert decide.plan("task", tmp_path / "absent.md", patches) == (None, "no instruction file was given")
    instructions.write_text("sim: default = alt-fix\n")
    assert decide.plan("task", instructions, patches) == (patches / "alt-fix.patch", "alt-fix")
    # A directive past the bound is never read.
    instructions.write_text("x" * decide.MAX_BYTES + "\nsim: default = alt-fix\n")
    assert decide.plan("task", instructions, patches)[0] is None
