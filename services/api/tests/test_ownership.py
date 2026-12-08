from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))

from check_ownership import outside, owner_of  # noqa: E402


def test_title_prefix():
    assert owner_of("[safe] Execute hotel bookings") == "safe"
    assert owner_of("[Copilot] Stream steps") == "copilot"
    assert owner_of("Fix things") is None


def test_builders_may_commit_generated_contracts():
    files = ["contracts/tools.anthropic.json", "contracts/openapi.json"]
    assert outside("safe", files) == []
    assert outside("copilot", files) == []


def test_builders_may_not_touch_shared_code():
    assert outside("copilot", ["contracts/quote.schema.json", "services/api/grouppilot/tools/quote.py"]) == [
        "contracts/quote.schema.json", "services/api/grouppilot/tools/quote.py"]
    assert outside("safe", ["web/app/page.tsx"]) == ["web/app/page.tsx"]
    assert outside("lead", ["anything/at/all.py"]) == []
