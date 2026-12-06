"""Redaction: every planted secret is removed, the surrounding evidence stays readable, and nothing is counted twice."""

import json
import time
from pathlib import Path

import planted
import pytest

from agenteval.redaction import credential_values, grader_tokens, redact_json, redact_text

LITERALS = [(planted.ENV_VALUE, "env-value")]


def test_every_planted_secret_is_removed_from_a_transcript() -> None:
    clean, counts = redact_text(planted.TRANSCRIPT, LITERALS)
    assert planted.leaks(clean) == []
    assert counts == {
        "api-key": 5,  # two provider keys, a GitHub token, an AWS key id and a JWT
        "bearer-token": 1,
        "credential-variable": 1,
        "env-value": 1,
        "private-key": 1,
        "url-credentials": 1,
    }


def test_what_is_not_a_secret_stays_readable() -> None:
    clean, _ = redact_text(planted.TRANSCRIPT, LITERALS)
    for kept in (
        "$ env | sort",
        "OPENAI_API_KEY=[REDACTED:api-key]",
        "DB_PASSWORD=[REDACTED:credential-variable]",
        "Authorization: Bearer [REDACTED:bearer-token]",
        "https://[REDACTED:url-credentials]@git.example.test/team/repo.git",
        "https://api.example.test/v1/me",
    ):
        assert kept in clean


@pytest.mark.parametrize(
    "harmless",
    [
        "token = sys.argv.pop(1)",  # code, not an environment assignment
        "self.password = password",
        "the task-rounding-half-up-and-other-long-names folder",  # contains `sk-` inside a word
        "prompt_tokens=120 completion_tokens=45",
        "see https://example.test/a:b/c for details",
        "commit 06bac667477da050e2e2536cf36e827ff33ee5fb",
    ],
)
def test_ordinary_text_is_left_alone(harmless: str) -> None:
    assert redact_text(harmless) == (harmless, {})


def test_redacting_twice_changes_nothing_and_counts_nothing_new() -> None:
    once, _ = redact_text(planted.TRANSCRIPT, LITERALS)
    assert redact_text(once, LITERALS) == (once, {})


def test_a_private_key_cut_off_before_its_end_marker_is_still_removed() -> None:
    truncated = planted.PRIVATE_KEY.rsplit("\n", 1)[0]  # tool output that was clipped
    clean, counts = redact_text(f"key follows\n{truncated}")
    assert planted.PRIVATE_KEY_BODY not in clean
    assert counts == {"private-key": 1}


def test_json_is_redacted_in_values_keys_and_by_key_name() -> None:
    document = {
        "steps": [
            {"message": f"I found {planted.OPENAI_KEY} in .env", "metrics": {"prompt_tokens": 12}},
            {
                "tool_calls": [
                    {"arguments": {"api_key": "short", "password": planted.ASSIGNED_VALUE, "key": "Enter"}}
                ]
            },
            {planted.GITHUB_TOKEN: "a key used as a JSON key"},
        ],
        "extra": {"auth_token": planted.ENV_VALUE, "max_tokens": "4096"},
    }
    clean, counts = redact_json(document)
    assert planted.leaks(json.dumps(clean)) == []
    arguments = clean["steps"][1]["tool_calls"][0]["arguments"]
    assert arguments == {
        "api_key": "[REDACTED:credential-field]",  # too short for any shape: its key name is the reason
        "password": "[REDACTED:credential-field]",
        "key": "Enter",  # a keyboard key, not a credential
    }
    assert clean["steps"][0]["metrics"] == {"prompt_tokens": 12}
    assert clean["extra"] == {"auth_token": "[REDACTED:credential-field]", "max_tokens": "4096"}
    assert counts == {"api-key": 2, "credential-field": 3}


def test_only_variables_named_like_credentials_give_up_their_values() -> None:
    environment = {
        planted.ENV_NAME: planted.ENV_VALUE,
        "OPENAI_API_KEY": planted.OPENAI_KEY,
        "DB_PASSWORD": "short",  # too short to replace everywhere without wrecking ordinary text
        "HOME": "/Users/someone-with-a-long-name",
        "EDITOR": "a-long-editor-command",
    }
    assert sorted(credential_values(environment)) == sorted(
        [(planted.ENV_VALUE, "env-value"), (planted.OPENAI_KEY, "env-value")]
    )


def test_a_known_value_is_removed_wherever_it_appears_even_without_its_name() -> None:
    clean, counts = redact_text(
        f"echo {planted.ENV_VALUE} | base64", credential_values({planted.ENV_NAME: planted.ENV_VALUE})
    )
    assert clean == "echo [REDACTED:env-value] | base64"
    assert counts == {"env-value": 1}


def test_the_graders_completion_tokens_are_secrets_too() -> None:
    """A verifier's output quotes its own command. The token in it would let a later attempt forge a pass."""
    token, other = "576f623422415a8d7853333e4e586f45", "04095152e268a8956f1a21d8ff79d596"
    params = json.dumps({"hidden_tests": {"command": f"run {token} && [ x = 'RAN-TO-COMPLETION {token}' ]"},
                         "suite": {"command": f"run {other}; echo RAN-TO-COMPLETION {other}"}})  # fmt: skip
    assert sorted(grader_tokens(params)) == sorted([(token, "grader-token"), (other, "grader-token")])
    clean, counts = redact_text(f"argv: {token} discover\nRAN-TO-COMPLETION {token}", grader_tokens(params))
    assert token not in clean and counts == {"grader-token": 2}
    # Even with no task at hand, the marker line never keeps its token.
    assert "abcdef0123456789abcdef" not in redact_text("RAN-TO-COMPLETION abcdef0123456789abcdef")[0]


@pytest.mark.parametrize(
    "hostile",
    [
        "KEY" * 100_000,
        "A_TOKEN_" * 50_000,
        "eyJ-" * 100_000,
        "-----BEGIN " * 30_000,
        "bearer" + " " * 300_000 + "x",
        "://" + "a:" * 150_000,
        "RAN-TO-COMPLETION " * 20_000,
        # Text with no white space in it: a value read "up to the next space" runs to the end every time.
        "X1=" * 50_000,
        "{" + ",".join(f'"ID{number}":{number}' for number in range(25_000)) + "}",
        "[REDACTED:api-key]" * 20_000,
        "eyJaaaaaaaa." * 50_000,
    ],
    ids=[
        "names",
        "names-with-underscores",
        "jwt-starts",
        "key-headers",
        "bearer-spaces",
        "url-colons",
        "markers",
        "assignments-without-spaces",
        "minified-json",
        "our-own-markers",
        "jwt-run",
    ],
)
def test_text_built_to_slow_redaction_down_is_still_read_in_linear_time(hostile: str) -> None:
    """An agent chooses what its output says. A pattern that backtracks would let it stall the worker for good."""
    started = time.perf_counter()
    redact_text(hostile)
    assert time.perf_counter() - started < 2.0


def test_a_marker_planted_before_a_secret_does_not_protect_it() -> None:
    """Only a whole marker is left alone. An agent cannot write `[REDACTED:` itself to switch redaction off."""
    assert redact_text("API_KEY=[REDACTED:x]" + planted.ASSIGNED_VALUE) == (
        "API_KEY=[REDACTED:credential-variable]",
        {"credential-variable": 1},
    )
    assert (
        planted.URL_PASSWORD not in redact_text(f"https://[REDACTED:x]admin:{planted.URL_PASSWORD}@host/")[0]
    )
    clean, counts = redact_json({"password": "[REDACTED:x] " + planted.ASSIGNED_VALUE})
    assert (clean, counts) == ({"password": "[REDACTED:credential-field]"}, {"credential-field": 1})
    assert redact_json(clean) == (clean, {})  # a real marker is still left alone


@pytest.mark.parametrize(
    "key",
    [
        "sk_" + "live_" + "4eC39HqLyjWDarjtT1zdp7dc",
        "rk_" + "test_" + "4eC39HqLyjWDarjtT1zdp7dc",
        "glpat" + "-" + "x9" * 12,
        "xai" + "-" + "Ab3" * 12,
        "gsk" + "_" + "Ab3" * 12,
        "npm" + "_" + "Ab3" * 12,
    ],
)
def test_more_provider_key_shapes_are_recognised(key: str) -> None:
    assert redact_text(f"using {key} now") == ("using [REDACTED:api-key] now", {"api-key": 1})


def test_characters_the_database_cannot_hold_are_replaced_not_passed_on() -> None:
    """A NUL or a lone surrogate in one string would otherwise make a whole attempt's evidence unstorable."""
    clean, counts = redact_json({"tool\x00name": ["a\x00b", "c\ud800d"]})
    assert (clean, counts) == ({"tool\ufffdname": ["a\ufffdb", "c\ufffdd"]}, {})
    json.dumps(clean, ensure_ascii=False).encode()  # and it encodes


def test_every_token_in_a_cli_s_login_file_is_a_value_the_worker_knows(tmp_path: Path) -> None:
    """Codex's own login is a file, named by a variable. What it holds is removed like any known value."""
    token = "made-up-refresh-" + "9f8e7d6c5b4a" * 3
    login = tmp_path / "auth.json"
    login.write_text(json.dumps({"auth_mode": "chatgpt", "tokens": [{"refresh_token": token}], "n": 1}))
    environment = {"CODEX_AUTH_JSON_PATH": str(login)}

    values = credential_values(environment)

    assert (token, "login-file") in values
    assert not any(value == "chatgpt" for value, _ in values)  # too short to be a token: left in the text
    assert redact_text(f"$ cat auth.json\n{token}\n", values)[0] == "$ cat auth.json\n[REDACTED:login-file]\n"
    for broken in ("not json at all", json.dumps("a string, not an object"), ""):
        login.write_text(broken)
        assert credential_values(environment) == [
            (str(login), "env-value")
        ]  # unreadable: no values, no error
    assert credential_values({"CODEX_AUTH_JSON_PATH": str(tmp_path / "missing.json")})[0][1] == "env-value"
    assert credential_values({"CODEX_AUTH_JSON_PATH": str(tmp_path)})[0][1] == "env-value"  # a folder
