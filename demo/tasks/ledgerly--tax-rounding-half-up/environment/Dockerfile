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

# Leak guard: the build fails if the start commit is not HEAD or the real fix is reachable.
RUN test "$(git -C /app rev-parse HEAD)" = 06bac667477da050e2e2536cf36e827ff33ee5fb \
    && ! git -C /app cat-file -e f8e08bfbae90fe913e1aefa7c041a1b2d8db9544
