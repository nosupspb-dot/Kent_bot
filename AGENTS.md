# Instructions for Codex

Before making changes, read:

1. `docs/KENT_CONSTITUTION.md`
2. `docs/TECHNICAL_ARCHITECTURE.md`
3. `docs/MVP_IMPLEMENTATION_PLAN.md`

## Priority of instructions

When requirements conflict, use this priority:

1. The current task explicitly given by the project owner
2. `docs/KENT_CONSTITUTION.md` for product behavior
3. `docs/TECHNICAL_ARCHITECTURE.md` for technical decisions
4. `docs/MVP_IMPLEMENTATION_PLAN.md` for implementation order
5. Existing code and README

Do not silently contradict these documents.

If a requested implementation conflicts with them, stop and describe the conflict before changing code.

## Development rules

- Work in a separate branch.
- Do not commit secrets or user data.
- Do not modify `main` directly.
- Keep each pull request focused on one task.
- Add or update tests for behavior changes.
- Run tests, linting, and type checking before finishing.
- Do not add unnecessary frameworks or abstractions.
- Do not implement later MVP stages prematurely.
- Never merge a pull request automatically.

## Product rule

Kent is a persistent French friend and character, not a conventional tutor or generic AI assistant.
