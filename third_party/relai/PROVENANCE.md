# Vendored from relai-ai/agent-eval-loop

- **Source:** https://github.com/relai-ai/agent-eval-loop
- **Commit:** `fc589eac4232d54e1582d89f8f2aa273d0f8b9d0` (2026-12-02). Its manifests
  say version 0.1.2, but the commit is ahead of the `v0.1.2` tag, so the commit id
  is the identifier.
- **License:** Apache-2.0, in `LICENSE` here. The upstream repository ships no
  NOTICE file.
- **Modifications:** none. Every file is a byte-identical copy.

| File here | Upstream path | SHA-256 |
|---|---|---|
| `LICENSE` | `LICENSE` | `c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4` |
| `bin/_common.py` | `skills/start/template/bin/_common.py` | `e541af02fc7b4f67d22786e40c1736e385489b26ed9021fedd9b59072ae45946` |
| `bin/apply_setup.py` | `skills/start/template/bin/apply_setup.py` | `8e21048c48660fe86bdccfa93017e85f73d3e7257af6bb75f1c8cf76a8f0cbdc` |
| `bin/check_task.py` | `skills/start/template/bin/check_task.py` | `a75f098a20cad5abb2738d95ec907010f273d530cd54aba1cf0c9e3884d950b6` |
| `bin/check_trajectory.py` | `skills/start/template/bin/check_trajectory.py` | `511eb579ee0b2f9831b90d934a568307e7e753c17aa71d702efb021fa290c205` |
| `bin/controls.py` | `skills/start/template/bin/controls.py` | `54f4aab6b06d471291295f979e07a8f6dd7691a96dbc34acaa0c59d7942e2772` |
| `bin/freeze.py` | `skills/start/template/bin/freeze.py` | `80bc63fe6adef1d9a8308c395ee209a55852654e38a4ef4d075b0d4651b1bc23` |
| `bin/summarize.py` | `skills/start/template/bin/summarize.py` | `d44bcb35359ef874a3d59203ffa0cc310840cd7719d9bfb7c6d7baf04f85275c` |
| `verifier/coding_checks.py` | `skills/coding-evals/verifier/coding_checks.py` | `2a81aafc8e9e428724e4c46e0b5f1afbd009515e96a2f82f504597caf5626f42` |
| `verifier/test.sh` | `skills/coding-evals/verifier/test.sh` | `13bf5ad8ee8d6ae384b3864d947a60cc6a3ac6dbd90dcfd4a5018edba9b17f4d` |

Each task under `demo/tasks/*/tests/` carries its own copy of `coding_checks.py`
and `test.sh`. That is how upstream intends the verifier to be used, and those
copies are unmodified too.

## Citation

Kattakinda, P., Wang, W., Feizi, S. *MergeReady-Bench: Evaluating and Improving
Coding Agents Beyond Test Passing.* arXiv:2612.02506, 2026.
