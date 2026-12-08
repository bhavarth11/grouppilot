# GroupPilot house rules

Every Claude session working in this repo follows these. Round 2 deliverables are due 24 Dec 2026, 23:59 IST.

## Who owns what
A PR may only touch its owner's folders, plus the two generated exports `contracts/tools.anthropic.json` and
`contracts/openapi.json`, which any PR may commit. The PR title prefix says who you are, and CI enforces it
(`scripts/check_ownership.py`).

| Prefix | Owner | Folders |
|---|---|---|
| `[safe]` | Builder 1: mock TBO, safe write layer, policy, MCP | `services/tbo_mock/`, `services/api/grouppilot/safewrite/`, `services/api/grouppilot/mcp/`, `services/api/tests/safewrite/`, `services/api/tests/reliability/`, `policy/` |
| `[copilot]` | Builder 2: copilot, trip page, guest link, seeds | `services/api/grouppilot/copilot/`, `services/api/grouppilot/trips/`, `services/api/tests/copilot/`, `services/api/tests/trips/`, `web/`, `seeds/` |
| `[lead]` | Lead: contracts and shared code | everything, including `contracts/`, `services/api/grouppilot/{contracts,core,tools,adapters,ops}/`, CI |

Need a change in a folder you don't own (a new contract field, a new column)? Ask the lead; don't edit it.
New tools go in your own folder: `safewrite/tools.py`, `copilot/tools.py` or `trips/tools.py`, using `@tool` from
`grouppilot.tools.registry`. They load automatically.

## Rules of the code
- Money is integer paise everywhere. Never a float. Format only at the edge with `core.money.inr`.
- Prices come only from TBO results (or the mock). The copilot never types a price.
- Tools are `read` or `propose`. No tool writes to TBO. Only `safewrite.execute` writes, and only with an
  approval token bound to the exact diff, total and trip version. Approval always happens in our UI, never in
  a bot or the copilot.
- Every TBO call goes through `adapters/tbo.py`. The mock mirrors TBO's paths and fields; anything we invented
  (transfers, `/sim/*`) is labelled as ours in the README.
- Rules live in `policy/policy.yaml`, read through `core.policy.get_policy()`. No magic numbers in code.
- Claude API: model `claude-opus-5-5`, adaptive thinking (never disable it), depth via
  `output_config={"effort": ...}`, `fallbacks="default"` with beta `server-side-fallback-2026-07-01`, check
  `stop_reason == "refusal"`, send content blocks back unchanged. The scripted copilot must keep working with no key.

## Every PR
- Small and daily. Branch from the latest `main`; rebase before opening.
- Run `make lint test contracts` and commit `contracts/` if it changed (CI diffs it).
- Tests for your code go in your tests subfolder. Tests run on SQLite and Postgres in CI.
- Title starts with your prefix, e.g. `[safe] Execute hotel bookings with rollback`.
- The lead merges green PRs every night and runs the full demo afterwards.
