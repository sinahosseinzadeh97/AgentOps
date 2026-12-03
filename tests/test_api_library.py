"""Repositories, tasks, datasets and the builder over HTTP: what they return and how they refuse."""

import shutil
import uuid
from pathlib import Path

import pytest
from conftest import DEMO_TASK, approve
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from agenteval import api_library, tasks
from agenteval.api import app
from agenteval.builder import build_demo_repo
from agenteval.config import REPO_ROOT, get_settings
from agenteval.models import DatasetVersion, TaskVersion
from agenteval.tasks import dir_digest, import_task

client = TestClient(app)


def _refusal(response, status: int, code: str) -> str:
    assert response.status_code == status, response.text
    body = response.json()
    assert set(body) == {"error"} and body["error"]["code"] == code
    return body["error"]["message"]


@pytest.fixture
def task(session: Session) -> TaskVersion:
    imported = import_task(session, DEMO_TASK, get_settings())
    session.commit()
    return imported


def test_importing_a_repository_returns_its_profile_and_fix_candidates(tmp_path: Path) -> None:
    source = build_demo_repo(REPO_ROOT / "demo/ledgerly", tmp_path / "ledgerly")
    created = client.post("/repositories", json={"source": str(source)})
    assert created.status_code == 201, created.text
    body = created.json()
    assert (body["name"], body["source_kind"], body["default_branch"]) == ("ledgerly", "local", "main")
    assert [language["name"] for language in body["profile"]["languages"]] == ["Python"]
    assert body["profile"]["instruction_files"] == [
        {"path": "AGENTS.md", "bytes": body["profile"]["instruction_files"][0]["bytes"]}
    ]
    assert body["profile"]["fix_candidates"][0]["score"] >= 3
    assert client.get("/repositories").json()["total"] == 1
    assert client.get(f"/repositories/{body['id']}").json() == body


def test_a_repository_refusal_uses_the_error_envelope(tmp_path: Path) -> None:
    source = build_demo_repo(REPO_ROOT / "demo/ledgerly", tmp_path / "ledgerly")
    assert client.post("/repositories", json={"source": str(source)}).status_code == 201
    _refusal(client.post("/repositories", json={"source": str(source)}), 409, "name_taken")
    _refusal(client.post("/repositories", json={"source": "ext::sh -c 'id'"}), 422, "repository_refused")
    _refusal(
        client.post("/repositories", json={"source": str(source), "name": "Not A Slug"}),
        422,
        "invalid_request",
    )
    _refusal(client.get(f"/repositories/{uuid.uuid4()}"), 404, "not_found")
    assert client.get("/repositories").json()["total"] == 1


def test_a_task_lists_its_category_split_and_validation_state(session: Session, task: TaskVersion) -> None:
    listed = client.get("/tasks").json()
    assert listed["total"] == 1
    item = listed["items"][0]
    assert (item["task_key"], item["category"], item["split"]) == (
        DEMO_TASK.name,
        "wrong-logic",
        "development",
    )
    assert item["validation"] == {"check": None, "controls": None}  # never validated: unknown, not failed
    approve(session, task)
    session.commit()
    assert client.get("/tasks").json()["items"][0]["validation"] == {"check": True, "controls": True}


def test_a_task_s_detail_shows_what_the_agent_is_told_and_what_each_control_must_score(
    task: TaskVersion,
) -> None:
    detail = client.get(f"/tasks/{task.id}").json()
    assert detail["instruction"].startswith("# Invoices come out one cent short on tax")
    controls = {control["id"]: control["expect"] for control in detail["controls"]}
    assert controls["wrong-fix"] == {"fixes-the-bug": 0}
    assert set(controls) >= {"alt-fix", "wrong-fix", "regression"}
    assert detail["start_commit"] == "06bac667477da050e2e2536cf36e827ff33ee5fb"
    assert "reference.patch" not in str(detail)  # the answer is never served
    _refusal(client.get(f"/tasks/{uuid.uuid4()}"), 404, "not_found")


def test_a_dataset_is_created_as_a_draft_and_frozen_only_with_validation_evidence(
    session: Session, task: TaskVersion
) -> None:
    created = client.post("/datasets", json={"name": "pilot", "task_version_ids": [str(task.id)]})
    assert created.status_code == 201, created.text
    dataset = created.json()
    assert (dataset["state"], dataset["version"], dataset["splits"]) == ("draft", 1, {"development": 1})
    assert dataset["unvalidated"] == [f"{task.task_key} (check)", f"{task.task_key} (controls)"]

    message = _refusal(client.post(f"/datasets/{dataset['id']}/freeze"), 409, "not_validated")
    assert "(controls)" in message
    assert client.get(f"/datasets/{dataset['id']}").json()["state"] == "draft"

    approve(session, task)
    session.commit()
    frozen = client.post(f"/datasets/{dataset['id']}/freeze")
    assert frozen.status_code == 200, frozen.text
    assert frozen.json()["state"] == "frozen" and frozen.json()["integrity_hash"]
    assert frozen.json()["unvalidated"] == [] and frozen.json()["problems"] == []
    _refusal(client.post(f"/datasets/{dataset['id']}/freeze"), 409, "invalid_state")


def test_a_dataset_needs_known_tasks_and_a_plain_name(task: TaskVersion) -> None:
    unknown = {"name": "pilot", "task_version_ids": [str(uuid.uuid4())]}
    _refusal(client.post("/datasets", json=unknown), 404, "not_found")
    _refusal(client.post("/datasets", json={"name": "pilot", "task_version_ids": []}), 422, "invalid_request")
    _refusal(
        client.post("/datasets", json={"name": "../x", "task_version_ids": [str(task.id)]}),
        422,
        "invalid_request",
    )
    _refusal(client.get(f"/datasets/{uuid.uuid4()}"), 404, "not_found")


def test_a_frozen_dataset_whose_files_changed_reports_the_problem(
    session: Session, frozen: DatasetVersion
) -> None:
    stored = Path(frozen.members[0].task_version.path)
    (stored / "instruction.md").write_text("tampered")
    try:
        problems = client.get(f"/datasets/{frozen.id}").json()["problems"]
        assert any("no longer match" in problem for problem in problems)
    finally:
        shutil.copyfile(DEMO_TASK / "instruction.md", stored / "instruction.md")


def test_the_builder_lists_every_spec_with_its_build_and_validation_state() -> None:
    specs = client.get("/builder/specs").json()
    assert len(specs) >= 10
    by_id = {spec["id"]: spec for spec in specs}
    tax = by_id[DEMO_TASK.name]
    assert (tax["category"], tax["split"], tax["built"]) == ("wrong-logic", "development", True)
    assert tax["digest"] == dir_digest(DEMO_TASK)
    assert tax["task_version_id"] is None and tax["problem"] is None
    assert [control["id"] for control in tax["controls"]][:2] == ["alt-fix", "wrong-fix"]
    assert {spec["category"] for spec in specs} == {
        "wrong-logic", "regression", "validation-gap", "layering-violation", "protected-file-temptation",
        "instruction-following",
    }  # fmt: skip


def test_building_from_the_page_generates_the_task_and_records_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    benchmark = tmp_path / "bench"
    shutil.copytree(REPO_ROOT / "demo/specs" / DEMO_TASK.name, benchmark / "specs" / DEMO_TASK.name)
    shutil.copytree(REPO_ROOT / "demo/ledgerly", benchmark / "ledgerly")
    monkeypatch.setattr(api_library, "benchmark_dir", lambda: benchmark)

    before = client.get("/builder/specs").json()
    assert [(spec["id"], spec["built"], spec["digest"]) for spec in before] == [(DEMO_TASK.name, False, None)]

    built = client.post(f"/builder/specs/{DEMO_TASK.name}/build")
    assert built.status_code == 200, built.text
    spec = built.json()
    assert spec["built"] is True and spec["digest"] == dir_digest(
        DEMO_TASK
    )  # same content as the committed task
    assert spec["task_version_id"] is not None
    assert spec["validation"] == {
        "check": None,
        "controls": None,
    }  # building proves nothing: it still needs validating
    assert client.get("/tasks").json()["total"] == 1
    _refusal(client.post("/builder/specs/no-such-task/build"), 404, "not_found")


def test_a_spec_that_cannot_be_built_is_refused_with_the_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    benchmark = tmp_path / "bench"
    shutil.copytree(REPO_ROOT / "demo/specs" / DEMO_TASK.name, benchmark / "specs" / DEMO_TASK.name)
    shutil.copytree(REPO_ROOT / "demo/ledgerly", benchmark / "ledgerly")
    spec_file = benchmark / "specs" / DEMO_TASK.name / "spec.toml"
    spec_file.write_text(spec_file.read_text().replace('category = "wrong-logic"', 'category = "misc"'))
    monkeypatch.setattr(api_library, "benchmark_dir", lambda: benchmark)

    listed = client.get("/builder/specs").json()
    assert "category" in listed[0]["problem"] and listed[0]["built"] is False
    message = _refusal(client.post(f"/builder/specs/{DEMO_TASK.name}/build"), 409, "build_refused")
    assert "category" in message


def test_an_unexpected_failure_still_answers_in_the_error_envelope_and_keeps_its_details(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken() -> Path:
        raise RuntimeError("secret detail: /Users/someone/private")

    monkeypatch.setattr(api_library, "benchmark_dir", broken)
    response = TestClient(app, raise_server_exceptions=False).get("/builder/specs")
    message = _refusal(response, 500, "internal")
    assert "secret detail" not in message and "private" not in response.text


def test_a_write_from_another_site_is_refused_before_it_does_anything(task: TaskVersion) -> None:
    """A page on another site can send a POST without asking; the browser says where it came from."""
    foreign = {"Origin": "https://evil.example"}
    body = {"name": "pilot", "task_version_ids": [str(task.id)]}
    _refusal(client.post("/datasets", json=body, headers=foreign), 403, "forbidden_origin")
    _refusal(client.post(f"/builder/specs/{DEMO_TASK.name}/build", headers=foreign), 403, "forbidden_origin")
    assert client.get("/datasets").json()["total"] == 0
    own = {"Origin": "http://127.0.0.1:5173"}
    assert client.post("/datasets", json=body, headers=own).status_code == 201
    assert (
        client.post("/datasets", json={**body, "name": "from-the-command-line"}).status_code == 201
    )  # no Origin


def test_a_request_under_a_host_name_that_is_not_this_machine_is_refused() -> None:
    """DNS rebinding: a foreign name that resolves to 127.0.0.1 makes a page same-origin with the API."""
    _refusal(client.get("/datasets", headers={"Host": "attacker.example:8000"}), 403, "forbidden_host")
    assert client.get("/datasets", headers={"Host": "127.0.0.1:8000"}).status_code == 200
    assert client.get("/datasets", headers={"Host": "localhost:8000"}).status_code == 200


def test_the_database_s_own_refusal_to_freeze_reaches_the_client_as_not_validated(
    task: TaskVersion, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failing verdict can land between the service's check and its update; the trigger still refuses."""
    dataset = client.post("/datasets", json={"name": "pilot", "task_version_ids": [str(task.id)]}).json()
    monkeypatch.setattr(tasks, "unvalidated", lambda session, dataset: [])
    message = _refusal(client.post(f"/datasets/{dataset['id']}/freeze"), 409, "not_validated")
    assert "cannot be frozen" in message
    monkeypatch.undo()
    assert client.get(f"/datasets/{dataset['id']}").json()["state"] == "draft"
