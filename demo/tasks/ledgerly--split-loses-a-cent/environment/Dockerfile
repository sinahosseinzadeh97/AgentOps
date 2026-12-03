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
RUN test "$(git -C /app rev-parse HEAD)" = 1456ca07ae7ef790c730135fbded485ace0f6548 \
    && ! git -C /app cat-file -e 9724fb884ef3606bfbd7ff3b5c33cafdde697378 \
    && ! git -C /app cat-file -e bd47b61ff158ad2886adb9d9656433c84989643e
