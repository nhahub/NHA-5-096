# Contributing to Nexus B2B

**Nobody pushes to `main` or `develop`.** Every change goes through a pull request and must pass the automatic CI
gates. GitHub enforces this, and the rules apply to admins too.

```
your branch ──PR──▶ develop ──PR──▶ main ──▶ goes live on the server automatically
```

## The workflow

```bash
git switch develop && git pull                 # 1. start from the latest develop
git switch -c feature/P2-3-lead-scoring        # 2. your own branch (any name except main/develop)
# ... work, commit (messages start with the task id: "P2-3: ...") ...
cd backend && uv run poe check                 # 3. same checks CI runs
cd frontend && npm run check
python .github/scripts/arch_guard.py
git push -u origin feature/P2-3-lead-scoring   # 4. push your branch
```

5. On GitHub, open a pull request **into `develop`** and fill in the template.
6. Wait for **`CI gate`** to turn green and get **1 approval** from a teammate. If GitHub says the branch is out of
   date, click **Update branch**. Then merge.
7. **Releases:** someone opens a pull request **from `develop` into `main`** and merges it with
   **"Create a merge commit"** once `CI gate` and `Branch policy` are green and it's approved. About a minute after
   CI passes on `main`, the server deploys it by itself. Nobody touches the server by hand.

## Rules GitHub enforces

| Rule | Why |
| --- | --- |
| No direct pushes, force-pushes or deletion of `main` / `develop` | All changes are reviewed and tested |
| PRs into `develop` need `CI gate` green, 1 approval, and an up-to-date branch | Your change is tested on top of everyone else's |
| Only `develop` can be merged into `main` (`Branch policy` check) | `main` is always something that passed `develop` first |
| Changes to `.github/`, `deploy/`, `CLAUDE.md` or `docs/CONTRACTS.md` need a code-owner approval (`.github/CODEOWNERS`) | Nobody can weaken the CI gates, the deploy or the contracts in their own PR |
| A new approval is needed after new commits are pushed | Approvals cover the code that actually merges |

## What `CI gate` checks

Backend lint, types, migrations (including a rollback round trip), tests with at least 70% coverage; frontend lint,
types, tests and production build; no secrets in the git history; no known-vulnerable dependencies; the
architecture rules from `CLAUDE.md`; and a smoke test that the whole app boots. Details are in
[docs/CI_CD.md](docs/CI_CD.md).

If a gate fails, open the failed job on the PR's **Checks** tab, fix the problem on your branch and push again. The
checks re-run by themselves.

## Also read

- [CLAUDE.md](CLAUDE.md): the rules every coding agent and person follows in this repo
- [docs/CONTRACTS.md](docs/CONTRACTS.md): tables, enums, interfaces, API routes. Contract changes are announced to
  the team first and go in their own PR whose title starts with `contract:`.
- [docs/CI_CD.md](docs/CI_CD.md): the full CI/CD and deployment reference
