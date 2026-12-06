"""Removes secrets from evidence before it is stored or served.

A secret is recognised in four ways, applied in this order:

1. **A value this process knows is secret**: the value of an environment variable named like a
   credential, and a task's completion tokens. Removed wherever it appears, with or without its name.
2. **A shape**: private-key blocks, credentials inside a URL, bearer tokens, and the key formats of
   the common providers.
3. **An assignment**: an upper-case variable named like a credential that is given a value.
4. **A field name** (JSON only): a string stored under a key such as `password` or `api_key`.

Removing too much costs a line of evidence; removing too little leaks a credential. Where the two
pull apart, this removes too much.

A NUL or half of a surrogate pair is replaced on the way through, so that one odd character cannot
make an attempt's evidence unstorable.

Limits, stated plainly: a secret that is encoded (base64, hex), split across strings, or neither
shaped like a key nor known to this process is not found. A lower-case `password=...` in free text, a
`--api-key value` argument and an `Authorization: Token ...` header are left alone, because they are
indistinguishable from ordinary text.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Iterable, Mapping
from typing import Any

Literal = tuple[str, str]  # (the secret value, the kind it is reported as)

MIN_LITERAL_LENGTH = 8  # shorter values would be replaced inside ordinary words
KINDS = (
    "api-key", "bearer-token", "credential-field", "credential-variable", "env-value", "grader-token",
    "private-key", "url-credentials",
)  # fmt: skip
_MARKER = r"\[REDACTED:(?:" + "|".join(KINDS) + r")\]"
# A value that is one of our own markers, with nothing after it but punctuation, is left alone: a second
# pass then changes and counts nothing. Text an agent wrote to look like a marker protects nothing behind it.
_REDACTED = re.compile(_MARKER + r"[^A-Za-z0-9]*")
# What a database column or a UTF-8 file cannot hold: a NUL, or half of a surrogate pair.
_UNSTORABLE = re.compile("[\x00\ud800-\udfff]")


def _mark(kind: str) -> str:
    return f"[REDACTED:{kind}]"


_CREDENTIAL_WORD = r"(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|AUTH)"
_ENV_NAME = re.compile(_CREDENTIAL_WORD, re.IGNORECASE)
_FIELD_NAME = re.compile(
    r"api[_-]?key|access[_-]?key|private[_-]?key|secret|passw(?:or)?d|credential|authorization|(?:^|[_-])token$",
    re.IGNORECASE,
)
_GRADER_TOKEN = re.compile(r"RAN-TO-COMPLETION ([0-9a-f]{16,})")

# Every pattern below is written to be read in one pass. The text is an agent's, up to megabytes of it,
# and a pattern that backtracks would let one line of output stall the worker. So: no two unbounded
# repeats over the same characters, and a look-behind wherever a match could otherwise restart mid-run.
# (kind, pattern, replacement). A replacement keeps what is not secret: the scheme, the marker word.
_SHAPES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    (
        "private-key",  # to the end marker, or to the end of the text when the output was cut off
        re.compile(
            r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----"
            r".*?(?:-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----|\Z)",
            re.DOTALL,
        ),
        _mark("private-key"),
    ),
    (
        "url-credentials",  # scheme://user:password@host
        re.compile(r"(?<=://)(?!" + _MARKER + r"@)[^\s/:@]+:[^\s/@]+(?=@)"),
        _mark("url-credentials"),
    ),
    (
        "bearer-token",
        re.compile(r"\b((?:bearer|basic)\s+)[A-Za-z0-9._~+/=-]{16,}", re.IGNORECASE),
        r"\1" + _mark("bearer-token"),
    ),
    (
        "api-key",
        re.compile(
            r"(?<![A-Za-z0-9])(?:"
            r"sk-[A-Za-z0-9_-]{16,}"  # OpenAI, Anthropic
            r"|[sr]k_(?:live|test)_[A-Za-z0-9]{16,}"  # Stripe
            r"|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}"  # GitHub
            r"|glpat-[A-Za-z0-9_-]{20,}"  # GitLab
            r"|(?:AKIA|ASIA)[0-9A-Z]{16}(?![0-9A-Z])"  # AWS access key id
            r"|AIza[0-9A-Za-z_-]{35}"  # Google
            r"|xox[abprs]-[A-Za-z0-9-]{10,}"  # Slack
            r"|hf_[A-Za-z0-9]{30,}|gsk_[A-Za-z0-9]{20,}|xai-[A-Za-z0-9]{20,}"  # Hugging Face, Groq, xAI
            r"|npm_[A-Za-z0-9]{30,}"  # npm
            r")"
        ),
        _mark("api-key"),
    ),
    (
        "api-key",  # a JSON web token; it may only start where a run of its own characters starts
        re.compile(r"(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
        _mark("api-key"),
    ),
    (
        "grader-token",
        re.compile(r"(RAN-TO-COMPLETION\s+)[0-9a-f]{16,}"),
        r"\1" + _mark("grader-token"),
    ),
)
# NAME=value, NAME: "value", "NAME": 'value'. The name is one run of capitals, matched whole and then
# checked for a credential word, so that a long run costs one look and not one per character.
_ASSIGNED = re.compile(r"(?<![A-Za-z0-9_])([A-Z0-9_]+)[\"']?\s*[:=]\s*")
_NAMED_LIKE_A_CREDENTIAL = re.compile(_CREDENTIAL_WORD)
_VALUE = re.compile(r"(\")[^\"\n]+\"|(')[^'\n]+'|[^\s\"']\S*")


def _assignments(text: str, counts: Counter[str]) -> str:
    """Replace the value given to each upper-case variable named like a credential."""
    pieces, done = [], 0
    for name in _ASSIGNED.finditer(text):
        # The name is checked before the value is read: a value runs to the next white space, and text
        # with none in it would pay for that pass once for every `NAME=` it holds.
        if name.start() < done or not _NAMED_LIKE_A_CREDENTIAL.search(name.group(1)):
            continue
        value = _VALUE.match(text, name.end())
        if value is None:
            continue
        quote = value.group(1) or value.group(2) or ""
        if _REDACTED.fullmatch(value.group(0).strip(quote)):
            continue
        pieces.append(text[done : name.end()] + quote + _mark("credential-variable") + quote)
        done = value.end()
        counts["credential-variable"] += 1
    return "".join(pieces) + text[done:]


def _redact(text: str, literals: Iterable[Literal], counts: Counter[str]) -> str:
    text = _UNSTORABLE.sub("�", text)
    for value, kind in sorted(literals, key=lambda literal: -len(literal[0])):  # the longest first
        found = text.count(value) if len(value) >= MIN_LITERAL_LENGTH else 0
        if found:
            text, counts[kind] = text.replace(value, _mark(kind)), counts[kind] + found
    for kind, pattern, replacement in _SHAPES:
        text, found = pattern.subn(replacement, text)
        counts[kind] += found
    return _assignments(text, counts)


def _walk(value: Any, literals: tuple[Literal, ...], counts: Counter[str]) -> Any:
    if isinstance(value, str):
        return _redact(value, literals, counts)
    if isinstance(value, list):
        return [_walk(item, literals, counts) for item in value]
    if not isinstance(value, dict):
        return value
    clean: dict[str, Any] = {}
    for key, item in value.items():
        if isinstance(item, str) and item and _FIELD_NAME.search(key) and not _REDACTED.fullmatch(item):
            counts["credential-field"] += 1
            item = _mark("credential-field")
        clean[_redact(key, literals, counts)] = _walk(item, literals, counts)
    return clean


def _report(counts: Counter[str]) -> dict[str, int]:
    return {kind: count for kind, count in sorted(counts.items()) if count}


def redact_text(text: str, literals: Iterable[Literal] = ()) -> tuple[str, dict[str, int]]:
    """The text without its secrets, and how many of each kind were removed."""
    counts: Counter[str] = Counter()
    return _redact(text, literals, counts), _report(counts)


def redact_json(value: Any, literals: Iterable[Literal] = ()) -> tuple[Any, dict[str, int]]:
    """A parsed JSON document without its secrets: every string, every key, and every credential field."""
    counts: Counter[str] = Counter()
    return _walk(value, tuple(literals), counts), _report(counts)


CODEX_LOGIN_FILE = "CODEX_AUTH_JSON_PATH"  # this variable's value is the path of Codex's own login file
LOGIN_FILES = (CODEX_LOGIN_FILE,)
MIN_TOKEN_LENGTH = 20  # of a string in a login file: a shorter one is a setting, not a token
MAX_LOGIN_FILE_BYTES = 1_000_000


def _login_file_tokens(path: str | None) -> list[str]:
    """Every string in a CLI's own login file that is long enough to be a token. Read here, kept nowhere."""
    try:
        with open(path or "", "rb") as file:
            content = json.loads(file.read(MAX_LOGIN_FILE_BYTES))
    except (OSError, ValueError):
        return []
    found: list[str] = []
    pending = [content] if isinstance(content, dict) else []
    while pending:
        item = pending.pop()
        if isinstance(item, dict):
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)
        elif isinstance(item, str) and len(item) >= MIN_TOKEN_LENGTH:
            found.append(item)
    return found


def credential_values(environment: Mapping[str, str]) -> list[Literal]:
    """The values of variables named like credentials. These are what an agent is most likely to echo.

    A variable that names a login file (ADR 0016) also gives the tokens in that file: the agent it is
    handed to can print them as easily as a key.
    """
    values = [
        (value, "env-value")
        for name, value in environment.items()
        if _ENV_NAME.search(name) and len(value) >= MIN_LITERAL_LENGTH
    ]
    for name in LOGIN_FILES:
        values += [(token, "login-file") for token in _login_file_tokens(environment.get(name))]
    return values


def named_like_a_credential(name: str) -> bool:
    """Whether a variable's name gives it away as a credential. Only then is its value removed from evidence."""
    return bool(_ENV_NAME.search(name))


def grader_tokens(params_text: str) -> list[Literal]:
    """The completion tokens in a task's tests/params.json. A verifier's output quotes its own commands."""
    return [(token, "grader-token") for token in sorted(set(_GRADER_TOKEN.findall(params_text)))]
