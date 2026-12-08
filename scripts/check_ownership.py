"""Fail a PR that touches files outside its owner's folders. The owner comes from the PR title prefix:
[lead], [safe] (builder 1: mock TBO, safe write, policy, MCP) or [copilot] (builder 2: copilot, trips, web,
seeds). Shared files (contracts, core, tools, CI) belong to the lead, so builders ask the lead to change them.

Run in CI:  python scripts/check_ownership.py "<PR title>" <base sha> <head sha>
"""

from __future__ import annotations

import fnmatch
import re
import subprocess
import sys

# Generated from code every owner changes (tool definitions, routes), so every PR may commit them.
# The hand-written contracts and their *.schema.json exports stay with the lead.
GENERATED_SHARED = ["contracts/tools.anthropic.json", "contracts/openapi.json"]

OWNERS: dict[str, list[str]] = {
    "safe": [
        "services/tbo_mock/*",
        "services/api/grouppilot/safewrite/*",
        "services/api/grouppilot/mcp/*",
        "services/api/tests/safewrite/*",
        "services/api/tests/reliability/*",
        "policy/*",
        "docs/workstreams/builder-1-*",
        *GENERATED_SHARED,
    ],
    "copilot": [
        "services/api/grouppilot/copilot/*",
        "services/api/grouppilot/trips/*",
        "services/api/tests/copilot/*",
        "services/api/tests/trips/*",
        "web/*",
        "seeds/*",
        "docs/workstreams/builder-2-*",
        *GENERATED_SHARED,
    ],
    "lead": ["*"],
}


def changed_files(base: str, head: str) -> list[str]:
    out = subprocess.run(["git", "diff", "--name-only", f"{base}...{head}"], check=True, capture_output=True,
                         text=True).stdout
    return [f for f in out.splitlines() if f]


def owner_of(title: str) -> str | None:
    m = re.match(r"\s*\[(lead|safe|copilot)\]", title, re.I)
    return m.group(1).lower() if m else None


def outside(owner: str, files: list[str]) -> list[str]:
    globs = OWNERS[owner]
    return [f for f in files if not any(fnmatch.fnmatch(f, g) for g in globs)]


def main(argv: list[str]) -> int:
    title, base, head = argv[1], argv[2], argv[3]
    owner = owner_of(title)
    if owner is None:
        print("PR title must start with [lead], [safe] or [copilot].")
        return 1
    bad = outside(owner, changed_files(base, head))
    if bad:
        print(f"[{owner}] PRs may not touch these files (ask the owner or the lead):")
        print("\n".join(f"  {f}" for f in bad))
        return 1
    print(f"Ownership OK for [{owner}].")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
