"""Release bookkeeping: which tag is the newest release, and which version comes next."""

import semver

# The kinds of change, largest first, and the part of the version each one bumps.
BUMPS = {"breaking": "major", "feature": "minor", "fix": "patch"}


def parse(tag: str) -> semver.Version:
    """A release tag such as "v1.4.0" or "1.4.0"."""
    return semver.Version.parse(tag.removeprefix("v"))


def latest_release(tags: list[str]) -> str:
    """The newest final release among the tags, as it was written; pre-releases do not count."""
    finals = [tag for tag in tags if parse(tag).prerelease is None]
    if not finals:
        raise ValueError("no final release among the tags")
    return max(finals, key=parse)


def next_version(current: str, changes: list[str]) -> str:
    """The version after `current` for a set of changes; the largest change decides."""
    unknown = sorted(set(changes) - set(BUMPS))
    if unknown:
        raise ValueError("unknown kinds of change: " + ", ".join(unknown))
    if not changes:
        raise ValueError("nothing changed, so there is no next version")
    part = next(BUMPS[kind] for kind in BUMPS if kind in changes)
    return str(getattr(parse(current), "bump_" + part)())
