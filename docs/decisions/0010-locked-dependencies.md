# 0010 Locked Python dependencies

**Decision.** `requirements.in` lists direct dependencies with sensible ranges.
`requirements.txt` is generated from it with exact versions and hashes for every
platform (`uv pip compile --universal --generate-hashes`), and is what the image,
CI and developers install. Development tools are in `requirements-dev.txt`.
Dependabot proposes updates; CI decides.

**Why.** The ranges let a fresh install pull SQLAlchemy 2.1, whose default
PostgreSQL driver is not installed. The code had not changed, yet the next image
would not have started. A current Qdrant client had likewise removed a method
the code calls.

**Also.** `langchain`, `llama-index`, `unstructured[all-docs]` and `passlib` are
imported nowhere and are dropped; they pull in PyTorch. `GitPython` is imported
by the Git connector but was never listed. If document parsing needs
`unstructured`, it comes back in the ingestion image only.

**Rejected.** Moving to Poetry or a `uv.lock` project: fine tools, but the
Dockerfile, CI and guides all use a requirements file, and the lock is the point.
