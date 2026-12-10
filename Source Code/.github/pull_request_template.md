## What and why

<!-- Task id (e.g. P2-3) and a short description of the change. -->

## How to test it

<!-- Steps a reviewer can follow, and what they should see. -->

## Checklist

- [ ] This PR targets `develop` (only `develop` → `main` release PRs target `main`)
- [ ] `uv run poe check`, `npm run check` and `python .github/scripts/arch_guard.py` pass locally
- [ ] New behaviour has tests
- [ ] New env vars are in `.env.example` with comments
- [ ] New endpoints match `docs/CONTRACTS.md` (contract changes go in their own `contract:` PR, announced to the team)
- [ ] An entry is appended to `docs/ai-dev-log.md`
- [ ] No secrets, tokens or real customer data in the diff
