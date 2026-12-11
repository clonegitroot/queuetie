# Product vision

queuetie makes professional render management approachable without
sacrificing technical depth. It turns the computers a creative team already
owns into a local-first render farm so people can spend their time creating.

| Audience | What they should be able to do |
| --- | --- |
| Designers and artists | Submit from their creative app with sensible defaults, check test frames, follow progress and retrieve finished work. |
| Producers and studio managers | See work that needs attention, understand progress and available capacity, and adjust priorities. |
| Technical operators | Pair, configure and maintain machines, tune render and storage settings, and diagnose failures. |

These needs overlap in a single application. A workstation can host a
personal queue. A studio can move that role to a dedicated manager while
keeping the same submitters and workers.

## Product principles

- Make everyday rendering a graphical workflow from setup to delivery.
- Automate reliably detectable choices. Use progressive disclosure for specialized choices and diagnostics.
- Identify the computer, queue or person affected by a change before applying it.
- Explain what went wrong and offer an action when queuetie can help.
- Keep documented CLI and deployment controls available for automation and technical operation.
- Recover from intermittent computers and preserve rendered output.
- Maintain first-party Blender and After Effects integrations through documented contracts.
- Earn each dependency and each increase in operational complexity.

See the [audience acceptance scenarios](PRODUCT-UX.md#acceptance-by-audience)
for how these principles are evaluated.

## Non-goals

The consolidation excludes public internet hosting, built-in cloud rendering, a distributed filesystem, a mobile app, and a plugin marketplace. It also excludes production tracking and dedicated review platforms. Automatic promotion of a second manager is a later decision, contingent on safe fencing and a demonstrated need.

The permanent outcomes are defined in [Requirements](REQUIREMENTS.md). The implementation order is in the [Roadmap](ROADMAP.md).
