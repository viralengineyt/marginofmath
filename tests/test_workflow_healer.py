"""Unit tests for the autonomous Workflow Healer, PR Fix & Management Approver Agent."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from engine.agents.workflow_healer import (
    RecoveryPlan,
    apply_and_verify_fix,
    classify_failure,
    diagnose_failure,
    execute_recovery,
    is_safe_fix_path,
    management_review_pr,
)


def test_classify_failure_resumes_when_bundle_exists() -> None:
    plan = classify_failure(
        run_id="12345",
        workflow_name="Daily Automated Short",
        log_text="YouTube upload HTTP 503",
        has_bundle_artifact=True,
    )
    assert plan.action == "resume_publish"
    assert plan.content_mode == "short"


def test_classify_failure_retries_transient_outage() -> None:
    plan = classify_failure(
        run_id="12346",
        workflow_name="Weekly Long-Form YouTube Episodes",
        log_text="TimeoutError: The read operation timed out",
        has_bundle_artifact=False,
    )
    assert plan.action == "retry_transient"
    assert plan.content_mode == "longform"


def test_classify_failure_diagnoses_code_or_qa_errors() -> None:
    plan = classify_failure(
        run_id="12347",
        workflow_name="Daily Automated Short",
        log_text="Joint Smoothness Gate failed: left_shoulder_deg jumped 40.71 deg/frame",
        has_bundle_artifact=False,
    )
    assert plan.action == "diagnose_and_pr"


def test_classify_failure_respects_loop_guard() -> None:
    plan = classify_failure(
        run_id="12348",
        workflow_name="Daily Automated Short",
        log_text="HTTP 429",
        has_bundle_artifact=True,
        already_recovered=True,
    )
    assert plan.action == "skip"


def test_is_safe_fix_path_blocks_workflows() -> None:
    assert is_safe_fix_path("engine/renderer/compositor.py") is True
    assert is_safe_fix_path(".github/workflows/daily_short.yml") is False
    assert is_safe_fix_path("../secrets.txt") is False


def test_apply_and_verify_fix_and_management_review(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HEALER_GEMINI_API_KEY", raising=False)
    target_dir = tmp_path / "engine" / "agents"
    target_dir.mkdir(parents=True)
    target_file = target_dir / "sample_mod.py"
    target_file.write_text("def greet():\n    return 'broken'\n", encoding="utf-8")

    diag = {
        "root_cause": "Returned broken string",
        "affected_file": "engine/agents/sample_mod.py",
        "search": "return 'broken'",
        "replace": "return 'fixed'",
        "suggested_fix": "Return 'fixed' instead of 'broken'",
    }
    fix_res = apply_and_verify_fix(diag, repo_root=tmp_path, run_tests=False)
    assert fix_res["applied"] is True
    assert "return 'fixed'" in target_file.read_text(encoding="utf-8")

    review = management_review_pr(
        workflow_name="Daily Automated Short",
        run_id="777",
        diagnosis=diag,
        fix_result=fix_res,
    )
    # Without an LLM reviewer the deterministic fallback never self-approves: a human reviews the PR.
    assert review["approved"] is False
    assert "human" in review["reason"]


def test_diagnose_failure_deterministic_fallback_without_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HEALER_GEMINI_API_KEY", raising=False)
    diag = diagnose_failure(
        workflow_name="Daily Automated Short",
        run_id="999",
        log_text="line1\nRuntimeError: MP4 QA Gate blocked short",
    )
    assert diag["source"] == "deterministic_fallback"
    assert "MP4 QA Gate" in diag["root_cause"]


def test_execute_recovery_dispatches_resume_retry_and_pr(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HEALER_GEMINI_API_KEY", raising=False)
    gh_calls: list[list[str]] = []
    git_calls: list[list[str]] = []

    def fake_gh(args: list[str], *, check: bool = True) -> SimpleNamespace:
        gh_calls.append(args)
        if args[:2] == ["pr", "create"]:
            return SimpleNamespace(returncode=0, stdout="https://github.com/viralengineyt/marginofmath/pull/99", stderr="")
        return SimpleNamespace(returncode=0, stdout="https://github.com/viralengineyt/marginofmath/issues/1", stderr="")

    def fake_git(args: list[str], *, check: bool = True) -> SimpleNamespace:
        git_calls.append(args)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("engine.agents.workflow_healer._run_gh", fake_gh)
    monkeypatch.setattr("engine.agents.workflow_healer._run_git", fake_git)

    res1 = execute_recovery(
        RecoveryPlan(action="resume_publish", reason="ok", run_id="555", workflow_name="Daily Automated Short", content_mode="short")
    )
    assert res1["dispatched"] == "video_pipeline.yml"

    res2 = execute_recovery(
        RecoveryPlan(action="retry_transient", reason="ok", run_id="556", workflow_name="Daily Automated Short", content_mode="short")
    )
    assert res2["dispatched"] == "daily_short.yml"

    # Full PR + Management Approval + Auto-Merge + Retrigger path (only when auto-merge is opted in)
    monkeypatch.setenv("HEALER_AUTO_MERGE", "true")
    monkeypatch.setattr(
        "engine.agents.workflow_healer.management_review_pr",
        lambda **kw: {"approved": True, "reviewer": "management_supervisor_gemini", "reason": "ok"},
    )
    target_dir = tmp_path / "engine" / "agents"
    target_dir.mkdir(parents=True)
    (target_dir / "mod.py").write_text("x = 1\n", encoding="utf-8")
    monkeypatch.setattr(
        "engine.agents.workflow_healer.apply_and_verify_fix",
        lambda diag, repo_root=tmp_path: {"applied": True, "pytest_passed": True, "file": "engine/agents/mod.py"},
    )
    res3 = execute_recovery(
        RecoveryPlan(
            action="diagnose_and_pr",
            reason="code",
            run_id="557",
            workflow_name="Daily Automated Short",
            diagnosis={"root_cause": "Bad value", "affected_file": "engine/agents/mod.py", "suggested_fix": "Set x = 2"},
        ),
        repo_root=tmp_path,
    )
    assert res3["management_review"]["approved"] is True
    assert res3["pr_url"].endswith("/pull/99")
    assert res3["merged_and_retriggered"] == "daily_short.yml"


def test_healer_retry_runs_are_never_retried_again() -> None:
    from engine.agents.workflow_healer import is_healer_retry

    assert is_healer_retry({"event": "workflow_dispatch", "actor": "github-actions[bot]"}) is True
    assert is_healer_retry({"event": "workflow_dispatch", "actor": "viralengineyt"}) is False
    assert is_healer_retry({"event": "schedule", "actor": "github-actions[bot]"}) is False


def test_classify_skips_resume_when_youtube_already_published() -> None:
    plan = classify_failure(
        run_id="12349",
        workflow_name="Daily Automated Short",
        log_text="git push rejected",
        has_bundle_artifact=True,
        youtube_already_published=True,
    )
    assert plan.action == "skip"
    assert "duplicate" in plan.reason


def test_pr_is_not_auto_merged_by_default(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HEALER_AUTO_MERGE", raising=False)
    gh_calls: list[list[str]] = []

    def fake_gh(args: list[str], *, check: bool = True) -> SimpleNamespace:
        gh_calls.append(args)
        return SimpleNamespace(returncode=0, stdout="https://github.com/o/r/pull/7", stderr="")

    monkeypatch.setattr("engine.agents.workflow_healer._run_gh", fake_gh)
    monkeypatch.setattr("engine.agents.workflow_healer._run_git", lambda args, check=True: SimpleNamespace(returncode=0, stdout="", stderr=""))
    monkeypatch.setattr(
        "engine.agents.workflow_healer.apply_and_verify_fix",
        lambda diag, repo_root=tmp_path: {"applied": True, "pytest_passed": True, "file": "engine/agents/mod.py"},
    )
    monkeypatch.setattr(
        "engine.agents.workflow_healer.management_review_pr",
        lambda **kw: {"approved": True, "reviewer": "management_supervisor_gemini", "reason": "ok"},
    )
    res = execute_recovery(
        RecoveryPlan(action="diagnose_and_pr", reason="code", run_id="9", workflow_name="Daily Automated Short",
                     diagnosis={"affected_file": "engine/agents/mod.py"}),
        repo_root=tmp_path,
    )
    assert res["pr_url"].endswith("/pull/7")
    assert "merged_and_retriggered" not in res
    assert not any(a[:2] == ["pr", "merge"] for a in gh_calls)


def test_failed_dispatch_is_reported_not_raised(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "engine.agents.workflow_healer._run_gh",
        lambda args, check=True: SimpleNamespace(returncode=1, stdout="", stderr="HTTP 422: Unexpected inputs"),
    )
    res = execute_recovery(
        RecoveryPlan(action="retry_transient", reason="ok", run_id="1", workflow_name="Daily Automated Short")
    )
    assert res["dispatched"] == ""
    assert "422" in res["dispatch_error"]


def test_apply_fix_tolerates_preexisting_failures_but_rejects_new_ones(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "engine" / "m.py"
    target.parent.mkdir(parents=True)
    target.write_text("V = 1\n", encoding="utf-8")
    diag = {"affected_file": "engine/m.py", "search": "V = 1", "replace": "V = 2"}

    runs = iter([(False, {"tests/a.py::old"}, "baseline"), (False, {"tests/a.py::old"}, "after")])
    monkeypatch.setattr("engine.agents.workflow_healer._run_pytest", lambda root, timeout_sec=420: next(runs))
    assert apply_and_verify_fix(diag, repo_root=tmp_path)["applied"] is True

    target.write_text("V = 1\n", encoding="utf-8")
    runs = iter([(False, {"tests/a.py::old"}, "baseline"), (False, {"tests/a.py::old", "tests/b.py::new"}, "after")])
    monkeypatch.setattr("engine.agents.workflow_healer._run_pytest", lambda root, timeout_sec=420: next(runs))
    res = apply_and_verify_fix(diag, repo_root=tmp_path)
    assert res["applied"] is False
    assert res["new_failures"] == ["tests/b.py::new"]
    assert target.read_text(encoding="utf-8") == "V = 1\n"
