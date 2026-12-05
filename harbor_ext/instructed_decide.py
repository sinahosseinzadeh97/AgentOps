"""What the simulated agent does on one task, as its instruction file says. Runs inside the trial container.

    python3 -I -S decide.py <task id> <instruction file> <folder of patches>

The instruction file is untrusted text. It is read here, in the container, and never on the host. A
directive is a whole line of the form

    sim: <task id, or "default"> = <variant>

where the variant names one of the task's own control patches, or `none`. A task's own line wins over
`default`, and of several lines for the same key the last wins. Every other line is prose and is ignored.
The text is walked once and no pattern is involved, so a file twice as large takes about twice as long.

Standard library only: this file is copied into the container as it is.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

MAX_BYTES = 64 * 1024  # what the platform stores; anything past it is not read
PREFIX = "sim:"
DEFAULT = "default"
NO_CHANGE = "none"
NAME_LIMIT = 100
NAME_CHARACTERS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789._-")


def _name(text: str) -> str | None:
    """A task id or a variant: short, and of characters that cannot leave a folder or reach a shell."""
    text = text.strip()
    if not 0 < len(text) <= NAME_LIMIT or not NAME_CHARACTERS.issuperset(text):
        return None
    return text


def choose(instructions: str, task: str) -> str | None:
    """The variant the instructions name for `task`, or None when no directive applies to it."""
    default = own = None
    for line in instructions.splitlines():
        line = line.strip()
        if not line.startswith(PREFIX):
            continue
        key, separator, value = line[len(PREFIX) :].partition("=")
        key, value = _name(key), _name(value)
        if not separator or key is None or value is None:
            continue
        if key == task:
            own = value
        elif key == DEFAULT:
            default = value
    return own or default


def plan(task: str, instructions: Path, patches: Path) -> tuple[Path | None, str]:
    """The patch to apply and the variant's name, or no patch and why."""
    try:
        with instructions.open("rb") as given:
            text = given.read(MAX_BYTES).decode("utf-8", errors="replace")
    except OSError:
        return None, "no instruction file was given"
    variant = choose(text, task)
    if variant is None:
        return None, "the instructions have no directive for this task"
    if variant == NO_CHANGE:
        return None, "the instructions name no change"
    patch = patches / f"{variant}.patch"
    if not patch.is_file():
        return None, f"no patch named {variant!r} for this task"
    return patch, variant


def main(arguments: list[str]) -> int:
    task, instructions, patches = arguments
    patch, said = plan(task, Path(instructions), Path(patches))
    if patch is None:
        print(f"simulated agent: no change ({said})")
        return 0
    print(f"simulated agent: applying {said}", flush=True)
    return subprocess.run(["git", "apply", "--whitespace=nowarn", str(patch)], check=False).returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
