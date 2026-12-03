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
RUN test "$(git -C /app rev-parse HEAD)" = bc76ebc3fa5d87519570ae12a01fcfbabe23c110 \
    && ! git -C /app cat-file -e 80983125243ab98c66bfe590e7d951b0d45cf94f \
    && ! git -C /app cat-file -e 54857d0cd3c60a1a2a8bf505afc667f1d7b7cfee
