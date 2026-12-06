# The newest release is reported as v1.9.0 after we shipped v1.10.0

Our release tags are v1.9.0, v1.10.0 and v1.2.0. `latest_release` says the newest
release is v1.9.0; it is v1.10.0.

Tags we wrote by hand without the leading `v`, such as `1.12.0`, are never reported
as the newest release, even when they are.

Pre-releases must still be left out, and the tag must come back exactly as it was
written.

Please fix this.
