"""Unit tests for the autonomous Workflow Healer & Recovery Agent."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from engine.agents.workflow_healer import (
    RecoveryPlan,
    classify_failure,
    diagnose_failure,
    execute_recovery,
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


def test_diagnose_failure_deterministic_fallback_without_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HEALER_GEMINI_API_KEY", raising=False)
    diag = diagnose_failure(
        workflow_name="Daily Automated Short",
        run_id="999",
        log_text="line1\nRuntimeError: MP4 QA Gate blocked short",
    )
    assert diag["source"] == "deterministic_fallback"
    assert "MP4 QA Gate" in diag["root_cause"]


def test_execute_recovery_dispatches_resume_and_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []

    def fake_gh(args: list[str], *, check: bool = True) -> SimpleNamespace:
        calls.append(args)
        return SimpleNamespace(returncode=0, stdout="https://github.com/viralengineyt/marginofmath/issues/1", stderr="")

    monkeypatch.setattr("engine.agents.workflow_healer._run_gh", fake_gh)

    res1 = execute_recovery(
        RecoveryPlan(action="resume_publish", reason="ok", run_id="555", workflow_name="Daily Automated Short", content_mode="short")
    )
    assert res1["dispatched"] == "video_pipeline.yml"
    assert "source_run_id=555" in calls[0]

    res2 = execute_recovery(
        RecoveryPlan(action="retry_transient", reason="ok", run_id="556", workflow_name="Daily Automated Short", content_mode="short")
    )
    assert res2["dispatched"] == "daily_short.yml"

    res3 = execute_recovery(
        RecoveryPlan(
            action="diagnose_and_pr",
            reason="code",
            run_id="557",
            workflow_name="Daily Automated Short",
            diagnosis={"root_cause": "NameError", "affected_file": "x.py", "suggested_fix": "import Any"},
        )
    )
    assert res3["issue_url"].endswith("/issues/1")
