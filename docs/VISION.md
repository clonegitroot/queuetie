# Product vision

queuetie makes the computers a creative team already owns available for rendering. It is a local-first render manager designed for independent creatives and small production studios, with the goal of an open-source core and a documented integration path.

| Audience | Environment | Workflow |
| --- | --- | --- |
| Independent creative | A few mixed-platform workstations that sleep, disconnect, or return to creative work. Shared storage is optional. | Submit inside the creative application, check sample frames, run the full sequence, and let available machines join or leave as needed. |
| Small production studio | Artists and producers share mixed workstations, often with a NAS and sometimes with dedicated compute. | Route work to suitable machines, prioritize delivery, review output, and see which jobs need attention without administering a distributed system. |

Both audiences use the same queue and execution model. A workstation can host a personal farm. A studio can move that role to a dedicated manager while keeping the same submitters and workers.

## Product principles

- Simple by default, with advanced controls where their value is clear.
- Minimal installation and administration on macOS, Windows, and Linux.
- Automatic recovery and efficient use of computers that are intermittently available.
- Blender and After Effects as first-party integrations sharing documented contracts.
- A lightweight, modular system that earns each dependency and each increase in operational complexity.

## Non-goals

The consolidation excludes public internet hosting, built-in cloud rendering, a distributed filesystem, a mobile app, and a plugin marketplace. It also excludes production tracking and dedicated review platforms. Automatic promotion of a second manager is a later decision, contingent on safe fencing and a demonstrated need.

The permanent outcomes are defined in [Requirements](REQUIREMENTS.md). The implementation order is in the [Roadmap](ROADMAP.md).
