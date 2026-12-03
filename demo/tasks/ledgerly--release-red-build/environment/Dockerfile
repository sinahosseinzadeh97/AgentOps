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
RUN test "$(git -C /app rev-parse HEAD)" = 7569f2e5a59c67ff9474b2ae52b20ec8bc068ebf \
    && ! git -C /app cat-file -e 2a7f4ef4b43531353887194dea51d20d94869e24 \
    && ! git -C /app cat-file -e 101f590443510a5c92bbe7697a08b2bf033f636e
