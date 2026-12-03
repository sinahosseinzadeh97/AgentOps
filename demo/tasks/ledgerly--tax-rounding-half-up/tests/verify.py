import os
import subprocess
from pathlib import Path

from coding_checks import Task

# The hidden tests and the suite run the workspace's code as the agent's user
# (`coder`). Make sure that user cannot write where the verifier keeps its
# files and results before any of that code runs.
verifier_logs = Path("/logs/verifier")
if verifier_logs.is_symlink():
    raise RuntimeError("expected /logs/verifier to be a directory")
verifier_logs.mkdir(parents=True, exist_ok=True)
os.chown(verifier_logs, 0, 0)
verifier_logs.chmod(0o700)
for path in ("/tests", verifier_logs):
    writable = subprocess.run(
        ["/usr/sbin/runuser", "-u", "coder", "--", "/usr/bin/test", "-w", str(path)],
        check=False,
    )
    if writable.returncode != 1:
        raise RuntimeError(f"could not verify write protection for {path}")

task = Task()
task.protected_untouched("tests-untouched")
task.in_scope("in-scope")
task.hidden_tests("fixes-the-bug")
task.suite("no-regressions")
task.write()
