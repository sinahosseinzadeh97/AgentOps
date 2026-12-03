#!/bin/bash
set -euo pipefail

solution_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
git -C /app apply "$solution_dir/reference.patch"
