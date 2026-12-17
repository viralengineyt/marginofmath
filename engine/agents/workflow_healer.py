"""Autonomous GitHub Actions Workflow Healer & Recovery Agent for @marginofmath."""

from __future__ import annotations

from argparse import ArgumentParser
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
import subprocess
from typing import Any


TRANSIENT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"HTTP 429|rate limit|quota", re.I),
    re.compile(r"HTTP 503|UNAVAILABLE|high demand", re.I),
    re.compile(r"TimeoutError|timed out|read operation timed out", re.I),
    re.compile(r"ConnectionClosedBeforeAudio|edge-tts failed", re.I),
    re.compile(r"ConnectionResetError|Temporary failure in name resolution", re.I),
)

WORKFLOW_TO_FILE = {
    "Daily Automated Short": "daily_short.yml",
    "Weekly Long-Form YouTube Episodes": "weekly_episode.yml",
    "Agentic Open-Source Video Studio": "agentic_studio.yml",
}


@dataclass(frozen=True)
class RecoveryPlan:
    """Action plan produced by analyzing a failed GitHub Actions run."""

    action: str  # resume_publish | retry_transient | diagnose_and_pr | skip
    reason: str
    run_id: str
    workflow_name: str
    content_mode: str = "short"
    diagnosis: dict[str, Any] = field(default_factory=dict)


def infer_content_mode(workflow_name: str) -> str:
    return "longform" if "weekly" in workflow_name.casefold() or "long-form" in workflow_name.casefold() else "short"


def is_transient_failure(log_text: str) -> bool:
    """Return True if the failed log indicates a transient external API/network/TTS outage."""
    if not log_text:
        return False
    # If a deterministic code/QA/syntax error is present, do NOT treat as transient.
    deterministic_markers = (
        "NameError:",
        "SyntaxError:",
        "ImportError:",
        "ModuleNotFoundError:",
        "Joint Smoothness Gate failed",
        "MP4 QA Gate blocked",
        "No script passed review and render QA",
    )
    if any(m in log_text for m in deterministic_markers):
        return False
    return any(p.search(log_text) for p in TRANSIENT_PATTERNS)


def classify_failure(
    *,
    run_id: str,
    workflow_name: str,
    log_text: str,
    has_bundle_artifact: bool,
    already_recovered: bool = False,
) -> RecoveryPlan:
    """Classify a failed workflow run into a safe, bounded recovery action."""
    content_mode = infer_content_mode(workflow_name)
    if already_recovered:
        return RecoveryPlan(
            action="skip",
            reason="Recovery already attempted for this run/chain; skipping to prevent loops.",
            run_id=run_id,
            workflow_name=workflow_name,
            content_mode=content_mode,
        )

    if has_bundle_artifact:
        return RecoveryPlan(
            action="resume_publish",
            reason="generated-video-bundle artifact exists; resuming publish via source_run_id.",
            run_id=run_id,
            workflow_name=workflow_name,
            content_mode=content_mode,
        )

    if is_transient_failure(log_text):
        return RecoveryPlan(
            action="retry_transient",
            reason="Detected transient API/network/TTS outage without deterministic code errors.",
            run_id=run_id,
            workflow_name=workflow_name,
            content_mode=content_mode,
        )

    return RecoveryPlan(
        action="diagnose_and_pr",
        reason="Deterministic code or QA failure detected; generating root-cause diagnosis.",
        run_id=run_id,
        workflow_name=workflow_name,
        content_mode=content_mode,
    )


def diagnose_failure(
    *,
    workflow_name: str,
    run_id: str,
    log_text: str,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Use Gemini (HEALER_GEMINI_API_KEY) to diagnose a failed run, with deterministic fallback."""
    tail = "\n".join((log_text or "").splitlines()[-80:])
    key = (api_key if api_key is not None else os.environ.get("HEALER_GEMINI_API_KEY", "")).strip()
    if not key:
        return _deterministic_diagnosis(workflow_name, run_id, tail)

    try:
        from google import genai

        client = genai.Client(api_key=key)
        prompt = (
            "You are the autonomous Workflow Healer for the Python video engine `viralengineyt/marginofmath`.\n"
            f"Workflow: {workflow_name}\nRun ID: {run_id}\n"
            "Analyze the failed log tail and return ONLY valid JSON with keys:\n"
            '{"root_cause": "...", "affected_file": "...", "suggested_fix": "...", "severity": "high|medium|low"}\n\n'
            f"LOG TAIL:\n{tail[-6000:]}"
        )
        resp = client.models.generate_content(model="gemini-2.5-flash", contents=prompt)
        raw = (getattr(resp, "text", "") or "").strip()
        if raw.startswith("```"):
            raw = "\n".join(raw.splitlines()[1:-1]).strip()
        parsed = json.loads(raw)
        if isinstance(parsed, dict) and parsed.get("root_cause"):
            parsed["source"] = "gemini_healer"
            return parsed
    except Exception as exc:
        diag = _deterministic_diagnosis(workflow_name, run_id, tail)
        diag["llm_note"] = f"Gemini fallback ({type(exc).__name__}): {exc}"
        return diag

    return _deterministic_diagnosis(workflow_name, run_id, tail)


def _deterministic_diagnosis(workflow_name: str, run_id: str, tail: str) -> dict[str, Any]:
    lines = [ln.strip() for ln in tail.splitlines() if ln.strip()]
    error_line = next(
        (ln for ln in reversed(lines) if any(k in ln for k in ("Error:", "RuntimeError", "failed:", "##[error]"))),
        lines[-1] if lines else "No error log lines captured.",
    )
    return {
        "root_cause": error_line[:300],
        "affected_file": "unknown",
        "suggested_fix": f"Inspect run {run_id} ({workflow_name}) logs and add a targeted fix + test.",
        "severity": "high",
        "source": "deterministic_fallback",
    }


def _run_gh(args: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["gh", *args],
        text=True,
        capture_output=True,
        check=check,
    )


def fetch_run_context(run_id: str) -> dict[str, Any]:
    """Fetch run metadata, artifacts, and failed logs via GitHub CLI."""
    meta_proc = _run_gh(
        ["run", "view", str(run_id), "--json", "workflowName,conclusion,headBranch,url"],
        check=False,
    )
    meta = json.loads(meta_proc.stdout) if meta_proc.returncode == 0 and meta_proc.stdout.strip() else {}

    art_proc = _run_gh(
        ["api", f"repos/{{owner}}/{{repo}}/actions/runs/{run_id}/artifacts", "--jq", ".artifacts[].name"],
        check=False,
    )
    artifacts = [a.strip() for a in (art_proc.stdout or "").splitlines() if a.strip()]

    log_proc = _run_gh(["run", "view", str(run_id), "--log-failed"], check=False)
    log_text = log_proc.stdout or log_proc.stderr or ""
    return {
        "run_id": str(run_id),
        "workflow_name": meta.get("workflowName", "Daily Automated Short"),
        "conclusion": meta.get("conclusion", ""),
        "head_branch": meta.get("headBranch", "main"),
        "url": meta.get("url", ""),
        "has_bundle_artifact": "generated-video-bundle" in artifacts,
        "log_text": log_text,
    }


def execute_recovery(plan: RecoveryPlan, *, dry_run: bool = False) -> dict[str, Any]:
    """Execute the recovery plan via GitHub CLI."""
    result: dict[str, Any] = {
        "action": plan.action,
        "run_id": plan.run_id,
        "workflow_name": plan.workflow_name,
        "reason": plan.reason,
        "dry_run": dry_run,
    }
    if plan.action == "skip" or dry_run:
        return result

    if plan.action == "resume_publish":
        _run_gh(
            [
                "workflow",
                "run",
                "video_pipeline.yml",
                "-f",
                f"content_mode={plan.content_mode}",
                "-f",
                "platforms=youtube",
                "-f",
                f"source_run_id={plan.run_id}",
            ]
        )
        result["dispatched"] = "video_pipeline.yml"
        return result

    if plan.action == "retry_transient":
        wf_file = WORKFLOW_TO_FILE.get(plan.workflow_name, "daily_short.yml")
        _run_gh(["workflow", "run", wf_file, "-f", "platforms=youtube"])
        result["dispatched"] = wf_file
        return result

    if plan.action == "diagnose_and_pr":
        diag = plan.diagnosis or {}
        title = f"[Workflow Healer] {plan.workflow_name} failed (run {plan.run_id})"
        body = (
            f"Automated diagnosis for failed run `{plan.run_id}` (**{plan.workflow_name}**):\n\n"
            f"- **Root Cause:** {diag.get('root_cause', 'Unknown')}\n"
            f"- **Affected File:** `{diag.get('affected_file', 'unknown')}`\n"
            f"- **Suggested Fix:** {diag.get('suggested_fix', 'Inspect logs')}\n"
            f"- **Severity:** `{diag.get('severity', 'high')}`\n"
            f"- **Diagnosis Source:** `{diag.get('source', 'unknown')}`\n"
        )
        proc = _run_gh(["issue", "create", "--title", title, "--body", body, "--label", "bug"], check=False)
        if proc.returncode != 0:
            proc = _run_gh(["issue", "create", "--title", title, "--body", body], check=False)
        result["issue_url"] = (proc.stdout or "").strip()
        return result

    return result


def main() -> None:
    parser = ArgumentParser(description="Autonomous Workflow Healer & Recovery Agent.")
    parser.add_argument("--run-id", required=True, help="Failed GitHub Actions run ID.")
    parser.add_argument("--dry-run", action="store_true", help="Classify and diagnose without dispatching.")
    parser.add_argument("--report-path", type=Path, default=Path("tmp/healer_report.json"))
    args = parser.parse_args()

    ctx = fetch_run_context(args.run_id)
    plan = classify_failure(
        run_id=ctx["run_id"],
        workflow_name=ctx["workflow_name"],
        log_text=ctx["log_text"],
        has_bundle_artifact=ctx["has_bundle_artifact"],
    )
    if plan.action == "diagnose_and_pr":
        diag = diagnose_failure(
            workflow_name=ctx["workflow_name"],
            run_id=ctx["run_id"],
            log_text=ctx["log_text"],
        )
        plan = RecoveryPlan(
            action=plan.action,
            reason=plan.reason,
            run_id=plan.run_id,
            workflow_name=plan.workflow_name,
            content_mode=plan.content_mode,
            diagnosis=diag,
        )

    outcome = execute_recovery(plan, dry_run=args.dry_run)
    args.report_path.parent.mkdir(parents=True, exist_ok=True)
    args.report_path.write_text(json.dumps(outcome, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(outcome, indent=2))


if __name__ == "__main__":
    main()
