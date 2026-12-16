# Queuetie contributor instructions
Use the [queuetie design system](docs/DESIGN_SYSTEM.md) for all user-interface changes.


Read [Vision](docs/VISION.md), [Requirements](docs/REQUIREMENTS.md), [Architecture](docs/ARCHITECTURE.md), [Roadmap](docs/ROADMAP.md), [Testing](docs/TESTING.md), and [Progress](docs/PROGRESS.md) before changing code. Use the [audit](docs/AUDIT.md) and [decision records](docs/decisions/README.md) for supporting evidence and trade-offs.

- Take one approved milestone at a time. Update its evidence, migration notes, and remaining work in Progress. Leave the milestone open until its acceptance checks pass.
- Preserve existing queue data, published outputs, user changes, and documented entry points. Run development work against disposable queues and build packages from an isolated copy. Keep customer assets, credentials, and queue contents out of source, tests, and build artifacts.
- Keep scheduling and state ownership in the manager. Keep renderer commands and project semantics in integrations. The dashboard and desktop shells use service interfaces.
- Treat worker loss, network interruption, and manager restart as normal. Test for preserved frame contents and rejection of stale publication when changing ownership, retry, or delivery.
- Prefer incremental changes and reuse existing logic. A rewrite, runtime dependency, or change to a compatibility contract needs a decision with evidence and migration steps.
- Run the relevant checks in Testing. Record the platform and feature paths you exercised, along with checks you could not run. Follow the [release guide](docs/RELEASING.md) when a release is requested.
