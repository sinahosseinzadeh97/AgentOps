# Releasing 2.0.0-rc.1 gives 2.0.1 instead of 2.0.0

We tagged 2.0.0-rc.1 and then only fixed bugs. `next_version("2.0.0-rc.1", ["fix"])`
says the release is 2.0.1; it should be 2.0.0, the version the release candidate was
for. The same happens with 1.5.0-rc.2 and a new feature (we get 1.6.0, not 1.5.0)
and with 3.0.0-beta.4 and a breaking change (we get 4.0.0, not 3.0.0).

When a pre-release is for a smaller version than the change needs, it must still be
bumped: 1.4.2-rc.1 with a new feature is 1.5.0. Final versions must bump exactly as
they do today.

Please fix this.
