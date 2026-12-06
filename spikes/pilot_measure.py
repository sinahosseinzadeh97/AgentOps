"""S8: the zero-cost measurements behind the pilot's cost estimate (docs/PILOT-GATE.md). Sends nothing.

uv run python spikes/pilot_measure.py judges <experiment> <out-dir>
    Builds the payload each model judge would be given for every graded attempt of the experiment,
    writes it under <out-dir>/<judge>/<check>/, and prints the sizes. Records nothing in the database.

.tools/harbor/bin/python spikes/pilot_measure.py tokens <dir>...
    Bytes and tokens of every file under each folder, one line per sub-folder. Harbor's environment
    has tiktoken and a copy of the cl100k_base encoding, so nothing is downloaded. cl100k_base is not
    the tokeniser of any model named in the estimate: it gives a measured ratio, not a bill.
"""

from __future__ import annotations

import os
import sys
from collections import defaultdict
from pathlib import Path

ENCODING = "cl100k_base"
ENCODING_FILE = "9b5ad71b2ce5302211f9c61530b329a4922fc6a4"  # tiktoken's cache name for that encoding


def judge_payloads(experiment: str, out: Path) -> None:
    from sqlalchemy import select

    from agenteval import judges, rubrics
    from agenteval.config import get_settings
    from agenteval.db import session_scope
    from agenteval.judge_request import Unjudgeable, build
    from agenteval.judging import _graded_attempts
    from agenteval.models import Experiment

    settings = get_settings()
    models = [judge for judge in judges.REGISTRY.values() if judge.kind == judges.MODEL]
    with session_scope() as session:
        found = rubrics.newest(session)
        experiment_id = session.scalars(select(Experiment.id).where(Experiment.name == experiment)).one()
        attempts = _graded_attempts(session, experiment_id)
        print(f"{experiment}: {len(attempts)} graded attempts")
        for judge in models:
            for check in rubrics.CHECKS:
                sizes, unavailable = [], 0
                for attempt in attempts:
                    try:
                        payload = judge.payload(build(attempt, found[check], settings))
                    except Unjudgeable:
                        unavailable += 1
                        continue
                    target = out / judge.name / check / f"{attempt.id}.json"
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(payload)
                    sizes.append(len(payload))
                mean = sum(sizes) // len(sizes) if sizes else 0
                print(
                    f"{judge.name:16s} {check:14s} built {len(sizes):3d}  unavailable {unavailable:3d}  "
                    f"bytes {sum(sizes):7d}  mean {mean:5d}  largest {max(sizes, default=0):5d}"
                )
        session.rollback()  # a measurement: nothing is recorded


def count_tokens(folders: list[Path]) -> None:
    import litellm  # only for the folder that holds the encoding

    cache = Path(litellm.__file__).parent / "litellm_core_utils" / "tokenizers"
    if not (cache / ENCODING_FILE).is_file():
        sys.exit(f"{ENCODING} is not on this machine, and this script downloads nothing")
    os.environ["TIKTOKEN_CACHE_DIR"] = str(cache)
    import tiktoken

    encoding = tiktoken.get_encoding(ENCODING)
    for folder in folders:
        groups: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
        for path in sorted(p for p in folder.rglob("*") if p.is_file() and ".git" not in p.parts):
            relative = path.relative_to(folder)
            group = groups[relative.parts[0] if len(relative.parts) > 1 else "."]
            text = path.read_bytes().decode("utf-8", errors="replace")
            group[0] += 1
            group[1] += len(text.encode())
            group[2] += len(encoding.encode(text, disallowed_special=()))
        print(f"{folder} ({ENCODING}): {len(groups)} sub-folder(s)")
        if not groups:
            continue
        for name, (files, size, tokens) in [
            *groups.items(),
            ("total", [sum(c) for c in zip(*groups.values())]),
        ]:
            ratio = f"{size / tokens:.2f}" if tokens else "-"
            print(f"  {name:40s} files {files:4d}  bytes {size:8d}  tokens {tokens:7d}  bytes/token {ratio}")


def main(argv: list[str]) -> int:
    if len(argv) == 3 and argv[0] == "judges":
        judge_payloads(argv[1], Path(argv[2]))
    elif len(argv) >= 2 and argv[0] == "tokens":
        count_tokens([Path(each) for each in argv[1:]])
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
