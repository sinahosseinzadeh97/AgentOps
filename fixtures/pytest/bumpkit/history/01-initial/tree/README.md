# bumpkit

The newest release and the next version, from a project's release tags.

```python
from bumpkit import latest_release, next_version

latest_release(["v0.9.0", "v1.0.0-rc.1", "v1.0.0"])  # "v1.0.0"
next_version("1.4.2", ["fix", "feature"])            # "1.5.0"
```

Tags are semantic versions, with or without a leading `v`. Pre-releases never
count as a release. The kinds of change are `breaking`, `feature` and `fix`;
the largest one decides the next version.

Install the pinned requirements and run the tests:

```
python3 -m pip install -r requirements.txt
python3 -m pytest
```
