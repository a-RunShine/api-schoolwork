"""Contract tests for the GitHub Actions workflow."""

from __future__ import annotations

from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
WORKFLOW_PATH = REPO_ROOT / ".github" / "workflows" / "ci.yml"


def _workflow() -> dict:
    with WORKFLOW_PATH.open(encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def _steps(job: dict) -> list[dict]:
    return job["steps"]


def test_workflow_has_the_two_expected_jobs() -> None:
    jobs = _workflow()["jobs"]

    assert set(jobs) == {"checks", "layout-stability"}
    # The layout job must run after lint/test, not in parallel with it.
    assert jobs["layout-stability"]["needs"] == "checks"


def test_checks_job_runs_ruff_and_pytest() -> None:
    commands = [step.get("run", "") for step in _steps(_workflow()["jobs"]["checks"])]
    joined = "\n".join(commands)

    assert "uv run ruff check src tests" in joined
    assert "uv run pytest" in joined


def test_all_actions_are_pinned_to_version_tags() -> None:
    for job_name, job in _workflow()["jobs"].items():
        for step in _steps(job):
            uses = step.get("uses")
            if uses is None:
                continue
            assert "@" in uses, f"{job_name}: {uses} is not pinned to a version"
            ref = uses.split("@", 1)[1]
            assert ref.startswith("v"), f"{job_name}: {uses} should use a v* tag, got {ref}"


def test_actions_use_node24_runtimes() -> None:
    """Pin the minimum majors that ship on node24.

    GitHub deprecated node20 actions and now force-runs them on node24, which
    produces a warning on every run. These floors are the first major of each
    action that ships node24 natively; lowering one brings the warning back.
    """
    floors = {
        "actions/checkout": 5,
        "actions/setup-node": 5,
        "astral-sh/setup-uv": 7,
    }

    for job_name, job in _workflow()["jobs"].items():
        for step in _steps(job):
            uses = step.get("uses")
            if uses is None:
                continue
            action, _, ref = uses.partition("@")
            floor = floors.get(action)
            if floor is None:
                continue
            major = int(ref.lstrip("v").split(".")[0])
            assert major >= floor, (
                f"{job_name}: {action}@{ref} runs on node20; "
                f"v{floor} or newer is required"
            )


def test_workflow_has_no_hardcoded_credentials() -> None:
    text = WORKFLOW_PATH.read_text(encoding="utf-8")

    # The workflow may name the variable to explain it stays server-side, but it must
    # never embed a literal token or a secret value.
    for marker in ("ghp_", "gho_", "github_pat_", "GITHUB_TOKEN=", "secrets.GITHUB_TOKEN"):
        assert marker not in text, f"workflow must not embed credentials: {marker}"
    assert "Authorization:" not in text


def test_layout_job_fails_loudly_when_chrome_is_missing() -> None:
    job = _workflow()["jobs"]["layout-stability"]

    # A skipped job is green in branch protection, so Chrome absence must fail instead.
    assert "if" not in job, "layout-stability must not be skipped conditionally"
    joined = "\n".join(step.get("run", "") for step in _steps(job))
    assert "::error::" in joined
    assert "exit 1" in joined


def test_layout_steps_have_timeouts() -> None:
    steps = {step.get("name"): step for step in _steps(_workflow()["jobs"]["layout-stability"])}

    for name in ("Start server", "Check layout stability"):
        assert steps[name].get("timeout-minutes") == 10, f"{name} needs timeout-minutes: 10"


def test_push_trigger_is_limited_to_master() -> None:
    workflow = _workflow()
    # PyYAML parses the unquoted "on" key as the boolean True.
    triggers = workflow.get("on", workflow.get(True))

    assert triggers["push"] == {"branches": ["master"]}
    assert "pull_request" in triggers
