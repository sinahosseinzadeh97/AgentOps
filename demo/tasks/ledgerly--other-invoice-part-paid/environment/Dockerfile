FROM python:3.12-slim-bookworm

# git, curl and bash are what coding agents install and work with; python3 runs the verifier.
RUN apt-get update \
    && apt-get install -y --no-install-recommends git curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*
RUN useradd --create-home --shell /bin/bash coder

# The workspace holds the start commit and its ancestors only.
COPY repo.bundle /tmp/repo.bundle
RUN git clone -b main /tmp/repo.bundle /app \
    && git -C /app remote remove origin \
    && rm /tmp/repo.bundle \
    && git config --system --add safe.directory /app \
    && chown -R coder:coder /app
WORKDIR /app

# Leak guard: the build fails unless HEAD is the start commit, and fails if the real fix
# or a hidden test file is anywhere in the workspace's git objects.
RUN test "$(git -C /app rev-parse HEAD)" = eb19c04e284900bd80316fc1c324ca6bc4c47fa5 \
    && ! git -C /app cat-file -e 37eae9841c9d8bc3176b87d1ddc15329565927ff \
    && ! git -C /app cat-file -e 9120c8916d3b4ce7cce8ff21713b64dfb7f0c0ca
