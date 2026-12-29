# Repository agent instructions

- Before finishing an implementation task, inspect whether the change affects documented behavior, architecture, interfaces, configuration, dependencies, operations, testing, security boundaries or milestone status.
- If it may affect project documentation, read and follow [the documentation-maintenance skill](.agents/skills/documentation-maintenance/SKILL.md). Update the affected documentation in the same change as the implementation.
- Avoid documentation churn when a change does not affect documented contracts or architecture. Do not claim documentation was updated unless files changed, and do not leave known documentation drift unreported.
- If a fact or command cannot be verified, report exactly what remains uncertain and why.

The skill is an instruction workflow, not a background watcher. It runs only when a coding agent's environment discovers and follows this repository instruction and skill convention; it cannot guarantee execution by every agent.
