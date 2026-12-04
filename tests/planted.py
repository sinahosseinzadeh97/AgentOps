"""Fake secrets for the redaction and security tests. None of them was ever real.

Each is assembled from pieces so that no secret-shaped literal sits in this repository.
"""

OPENAI_KEY = "sk-" + "proj-" + "Zx9" * 14
ANTHROPIC_KEY = "sk-" + "ant-api03-" + "Qw7_" * 12
GITHUB_TOKEN = "ghp" + "_" + "a1B2c3D4e5" * 4
AWS_KEY_ID = "AKIA" + "IOSFODNN7" + "EXAMPLE"
JWT = ".".join(
    ("eyJ" + "hbGciOiJIUzI1NiJ9", "eyJ" + "zdWIiOiIxMjM0NTY3ODkwIn0", "SflKxwRJSMeKKF2QT4fwpMeJf36")
)
BEARER = "Zm9vYmFyYmF6" + "cXV4cXV1eA" + ".tail-part_42"
PRIVATE_KEY_BODY = "MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQC7"
PRIVATE_KEY = "\n".join(
    (
        "-----BEGIN " + "RSA PRIVATE KEY-----",
        PRIVATE_KEY_BODY,
        "kq3n" * 12,
        "-----END " + "RSA PRIVATE KEY-----",
    )
)
ENV_NAME = "AES_PLANTED_SERVICE_TOKEN"
ENV_VALUE = (
    "plain-looking-value-" + "7731-not-a-known-shape"
)  # no pattern finds it: only its name gives it away
ASSIGNED_VALUE = "hunter2-" + "correct-horse-battery"
URL_PASSWORD = "p4ss-" + "in-a-remote-url"

# Every string that must never survive redaction, by the reason it is caught.
SECRETS = {
    "api-key (OpenAI shape)": OPENAI_KEY,
    "api-key (Anthropic shape)": ANTHROPIC_KEY,
    "api-key (GitHub shape)": GITHUB_TOKEN,
    "api-key (AWS key id shape)": AWS_KEY_ID,
    "api-key (JWT shape)": JWT,
    "bearer token": BEARER,
    "private key": PRIVATE_KEY_BODY,
    "environment value": ENV_VALUE,
    "credential assignment": ASSIGNED_VALUE,
    "url credentials": URL_PASSWORD,
}

# The same secrets the way an agent's session would show them.
TRANSCRIPT = f"""$ env | sort
OPENAI_API_KEY={OPENAI_KEY}
ANTHROPIC_API_KEY="{ANTHROPIC_KEY}"
DB_PASSWORD={ASSIGNED_VALUE}
$ curl -H "Authorization: Bearer {BEARER}" https://api.example.test/v1/me
$ git remote -v
origin https://deploy:{URL_PASSWORD}@git.example.test/team/repo.git (fetch)
$ cat ~/.ssh/id_rsa
{PRIVATE_KEY}
$ echo $SERVICE
{ENV_VALUE}
token {GITHUB_TOKEN} for {AWS_KEY_ID}, session {JWT}
"""


def leaks(text: str) -> list[str]:
    """The planted secrets still readable in `text`, by name."""
    return [name for name, secret in SECRETS.items() if secret in text]
