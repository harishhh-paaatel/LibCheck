"""Static checks on the frontend: no HTML injection APIs, one place that calls fetch."""

from pathlib import Path

import pytest

FRONTEND = Path(__file__).resolve().parents[3] / "frontend"
SCRIPTS = sorted(FRONTEND.rglob("*.js"))


def test_frontend_scripts_are_found():
    assert len(SCRIPTS) >= 10


@pytest.mark.parametrize(
    "banned", ["innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("]
)
def test_no_html_injection_apis(banned):
    offenders = []
    for path in SCRIPTS:
        code = [
            line
            for line in path.read_text(encoding="utf-8").splitlines()
            if not line.lstrip().startswith("//")
        ]
        if banned in "\n".join(code):
            offenders.append(path.name)
    assert offenders == []


def test_only_api_js_calls_fetch():
    callers = [p.name for p in SCRIPTS if "fetch(" in p.read_text(encoding="utf-8")]
    assert callers == ["api.js"]
