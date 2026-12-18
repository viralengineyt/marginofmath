"""Autonomous GitHub Actions Workflow Healer, Code-Fix PR & Management Approver Agent."""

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

ALLOWED_FIX_PREFIXES = ("engine/", "analytics_loop.py", "config/")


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


def is_safe_fix_path(rel_path: str) -> bool:
    """Allow automated fixes only on application code/config, never on CI workflows or secrets."""
    norm = (rel_path or "").replace("\\", "/").lstrip("./")
    if not norm or ".." in norm or norm.startswith(".github/"):
        return False
    return norm.startswith(ALLOWED_FIX_PREFIXES)


def is_transient_failure(log_text: str) -> bool:
    """Return True if the failed log indicates a transient external API/network/TTS outage."""
    if not log_text:
        return False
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


def automatic_recovery_allowed(*, event: str, head_branch: str) -> tuple[bool, str]:
    """Only scheduled runs on main are auto-recovered.

    Recovery re-dispatches with platforms=youtube, so recovering a manual preview run
    (platforms=none) or a branch test run would publish a video nobody asked for, and
    recovering a healer-dispatched retry (event=workflow_dispatch) would loop.
    """
    if (head_branch or "").strip() != "main":
        return False, f"Run is on branch {head_branch!r}, not main; automatic recovery only handles main."
    if (event or "").strip() != "schedule":
        return False, (
            f"Run was triggered by {event!r}, not the schedule; automatic recovery skips manual, "
            "preview and healer-retry runs so it never publishes unrequested videos or loops."
        )
    return True, ""


def classify_failure(
    *,
    run_id: str,
    workflow_name: str,
    log_text: str,
    has_bundle_artifact: bool,
    already_recovered: bool = False,
    youtube_already_published: bool = False,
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

    if youtube_already_published:
        return RecoveryPlan(
            action="skip",
            reason="publish_youtube succeeded in this run; failure came later. Not re-publishing to avoid a duplicate upload.",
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

    if "Short held:" in (log_text or ""):
        return RecoveryPlan(
            action="retry_transient",
            reason=(
                "Short was held because its script review failed and no writer could fix it; "
                "nothing was published. Trying once more with a fresh script."
            ),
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
        reason="Deterministic code or QA failure detected; generating root-cause diagnosis and PR fix.",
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
    """Use Gemini (HEALER_GEMINI_API_KEY) to diagnose a failed run and propose a targeted fix."""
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
            '{"root_cause": "...", "affected_file": "engine/...", "search": "exact snippet if fixable or empty", '
            '"replace": "replacement snippet or empty", "suggested_fix": "...", "severity": "high|medium|low"}\n\n'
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
        "search": "",
        "replace": "",
        "suggested_fix": f"Inspect run {run_id} ({workflow_name}) logs and add a targeted fix + test.",
        "severity": "high",
        "source": "deterministic_fallback",
    }


_FAILED_LINE = re.compile(r"^(?:FAILED|ERROR) (\S+)", re.M)


def _run_pytest(repo_root: Path, timeout_sec: int = 420) -> tuple[bool, set[str] | None, str]:
    """Run pytest; return (passed, failed node ids or None if pytest could not run, output)."""
    try:
        proc = subprocess.run(
            ["python", "-m", "pytest", "-q", "-rfE", "-p", "no:cacheprovider"],
            cwd=str(repo_root),
            text=True,
            capture_output=True,
            check=False,
            timeout=timeout_sec,
        )
    except subprocess.TimeoutExpired as exc:
        return False, None, f"pytest timed out after {timeout_sec}s: {exc}"
    output = (proc.stdout or "") + "\n" + (proc.stderr or "")
    if proc.returncode == 0:
        return True, set(), output
    if proc.returncode in (1,):  # tests ran, some failed
        return False, set(_FAILED_LINE.findall(output)), output
    return False, None, output  # usage error / no tests / pytest missing


def apply_and_verify_fix(
    diagnosis: dict[str, Any],
    *,
    repo_root: Path = Path("."),
    run_tests: bool = True,
) -> dict[str, Any]:
    """Safely apply a proposed search/replace fix on allowed files and verify with pytest."""
    rel_file = str(diagnosis.get("affected_file") or "").strip()
    search = str(diagnosis.get("search") or "")
    replace = str(diagnosis.get("replace") or "")
    if not is_safe_fix_path(rel_file) or not search or search == replace:
        return {"applied": False, "pytest_passed": False, "reason": "No safe actionable patch provided."}

    target = (repo_root / rel_file).resolve()
    if not target.exists() or not target.is_file():
        return {"applied": False, "pytest_passed": False, "reason": f"Target file not found: {rel_file}"}

    original = target.read_text(encoding="utf-8")
    if search not in original:
        return {"applied": False, "pytest_passed": False, "reason": f"Search snippet not found in {rel_file}"}

    baseline_failures: set[str] | None = None
    if run_tests:
        baseline_ok, baseline_failures, _ = _run_pytest(repo_root)
        if baseline_failures is None and not baseline_ok:
            return {"applied": False, "pytest_passed": False, "reason": "pytest could not run (is it installed?)."}

    updated = original.replace(search, replace, 1)
    target.write_text(updated, encoding="utf-8")

    if run_tests:
        ok, failures, output = _run_pytest(repo_root)
        new_failures = (failures or set()) - (baseline_failures or set())
        if failures is None or (not ok and (new_failures or not baseline_failures)):
            target.write_text(original, encoding="utf-8")
            return {
                "applied": False,
                "pytest_passed": False,
                "reason": "Proposed fix failed pytest (new failures vs. main); reverted.",
                "new_failures": sorted(new_failures)[:20],
                "test_output": output[-1200:],
            }

    return {
        "applied": True,
        "pytest_passed": True,
        "file": rel_file,
        "diff_summary": f"Updated {rel_file} ({len(search)} -> {len(replace)} chars)",
    }


def management_review_pr(
    *,
    workflow_name: str,
    run_id: str,
    diagnosis: dict[str, Any],
    fix_result: dict[str, Any],
    api_key: str | None = None,
) -> dict[str, Any]:
    """Top-most Management Agent reviews the error, resolution, and test verification before PR approval."""
    if not fix_result.get("applied") or not fix_result.get("pytest_passed"):
        return {
            "approved": False,
            "reviewer": "management_supervisor",
            "reason": "Fix was not applied or failed pytest verification.",
        }

    rel_file = str(fix_result.get("file") or diagnosis.get("affected_file") or "")
    if not is_safe_fix_path(rel_file):
        return {
            "approved": False,
            "reviewer": "management_supervisor",
            "reason": f"File outside allowed autonomous fix scope: {rel_file}",
        }

    key = (api_key if api_key is not None else os.environ.get("HEALER_GEMINI_API_KEY", "")).strip()
    if key:
        try:
            from google import genai

            client = genai.Client(api_key=key)
            prompt = (
                "You are the Top-Most Management Supervisor Agent approving an autonomous bugfix PR.\n"
                f"Workflow: {workflow_name} (Run {run_id})\n"
                f"Root Cause: {diagnosis.get('root_cause')}\n"
                f"Resolution: {diagnosis.get('suggested_fix')}\n"
                f"Changed File: {rel_file}\n"
                f"Pytest Passed: {fix_result.get('pytest_passed')}\n"
                'Return ONLY JSON: {"approved": true|false, "reason": "..."}'
            )
            resp = client.models.generate_content(model="gemini-2.5-flash", contents=prompt)
            raw = (getattr(resp, "text", "") or "").strip()
            if raw.startswith("```"):
                raw = "\n".join(raw.splitlines()[1:-1]).strip()
            parsed = json.loads(raw)
            if isinstance(parsed, dict) and "approved" in parsed:
                return {
                    "approved": bool(parsed["approved"]),
                    "reviewer": "management_supervisor_gemini",
                    "reason": str(parsed.get("reason") or "Reviewed error, fix, and test pass."),
                }
        except Exception:
            pass

    return {
        "approved": False,
        "reviewer": "management_supervisor_deterministic",
        "reason": f"LLM review unavailable; tests pass and scope ({rel_file}) is safe, but a human must review this PR.",
    }


def _run_gh(args: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["gh", *args], text=True, capture_output=True, check=check)


def _run_git(args: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], text=True, capture_output=True, check=check)


HEALER_ACTORS = ("github-actions[bot]",)


def is_healer_retry(run_info: dict[str, Any]) -> bool:
    """A run the healer itself dispatched (workflow_dispatch by the Actions bot) is never retried again."""
    return str(run_info.get("event") or "") == "workflow_dispatch" and str(run_info.get("actor") or "") in HEALER_ACTORS


def fetch_run_context(run_id: str) -> dict[str, Any]:
    """Fetch run metadata, artifacts, and failed logs via GitHub CLI."""
    meta_proc = _run_gh(
        ["run", "view", str(run_id), "--json", "workflowName,conclusion,headBranch,url,event"],
        check=False,
    )
    meta = json.loads(meta_proc.stdout) if meta_proc.returncode == 0 and meta_proc.stdout.strip() else {}

    art_proc = _run_gh(
        ["api", f"repos/{{owner}}/{{repo}}/actions/runs/{run_id}/artifacts", "--jq", ".artifacts[].name"],
        check=False,
    )
    artifacts = [a.strip() for a in (art_proc.stdout or "").splitlines() if a.strip()]

    run_proc = _run_gh(
        [
            "api",
            f"repos/{{owner}}/{{repo}}/actions/runs/{run_id}",
            "--jq",
            "{event: .event, actor: .triggering_actor.login, attempt: .run_attempt}",
        ],
        check=False,
    )
    run_info = json.loads(run_proc.stdout) if run_proc.returncode == 0 and run_proc.stdout.strip() else {}

    jobs_proc = _run_gh(
        [
            "api",
            f"repos/{{owner}}/{{repo}}/actions/runs/{run_id}/jobs?per_page=100",
            "--jq",
            ".jobs[] | [.name, (.conclusion // \"\")] | @tsv",
        ],
        check=False,
    )
    youtube_published = False
    for line in (jobs_proc.stdout or "").splitlines():
        name, _, conclusion = line.partition("\t")
        if "publish_youtube" in name and conclusion.strip() == "success":
            youtube_published = True

    log_proc = _run_gh(["run", "view", str(run_id), "--log-failed"], check=False)
    log_text = log_proc.stdout or log_proc.stderr or ""
    return {
        "already_recovered": is_healer_retry(run_info),
        "youtube_already_published": youtube_published,
        "run_id": str(run_id),
        "workflow_name": meta.get("workflowName", "Daily Automated Short"),
        "conclusion": meta.get("conclusion", ""),
        "head_branch": meta.get("headBranch", "main"),
        "event": meta.get("event", ""),
        "url": meta.get("url", ""),
        "has_bundle_artifact": "generated-video-bundle" in artifacts,
        "log_text": log_text,
    }


def execute_recovery(plan: RecoveryPlan, *, dry_run: bool = False, repo_root: Path = Path(".")) -> dict[str, Any]:
    """Execute the recovery plan via GitHub CLI, including PR creation & management approval."""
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
            ],
            check=False,
        )
        result["dispatched"] = "video_pipeline.yml"
        return result

    if plan.action == "retry_transient":
        wf_file = WORKFLOW_TO_FILE.get(plan.workflow_name, "daily_short.yml")
        proc = _run_gh(["workflow", "run", wf_file, "-f", "platforms=youtube"], check=False)
        result["dispatched"] = wf_file if proc.returncode == 0 else ""
        if proc.returncode != 0:
            result["dispatch_error"] = (proc.stderr or proc.stdout or "").strip()[-500:]
        return result

    if plan.action == "diagnose_and_pr":
        diag = plan.diagnosis or {}
        fix_res = apply_and_verify_fix(diag, repo_root=repo_root)
        result["fix_result"] = fix_res

        if fix_res.get("applied") and fix_res.get("pytest_passed"):
            review = management_review_pr(
                workflow_name=plan.workflow_name,
                run_id=plan.run_id,
                diagnosis=diag,
                fix_result=fix_res,
            )
            result["management_review"] = review
            branch = f"healer/fix-{plan.run_id}"
            _run_git(["config", "user.name", "marginofmath-healer"])
            _run_git(["config", "user.email", "healer@users.noreply.github.com"])
            _run_git(["checkout", "-b", branch])
            _run_git(["add", fix_res["file"]])
            _run_git(["commit", "-m", f"fix(healer): resolve {plan.workflow_name} failure (run {plan.run_id})"])
            _run_git(["push", "-u", "origin", branch])

            pr_title = f"fix(healer): {plan.workflow_name} failure (run {plan.run_id})"
            pr_body = (
                f"Autonomous Workflow Healer fix for failed run `{plan.run_id}`.\n\n"
                f"- **Root Cause:** {diag.get('root_cause', 'Unknown')}\n"
                f"- **Resolution:** {diag.get('suggested_fix', '')}\n"
                f"- **Verification:** `pytest -q` passed\n"
                f"- **Management Review ({review.get('reviewer')}):** "
                f"`approved={review.get('approved')}` — {review.get('reason')}\n\n"
                "This patch was written by an LLM from failed-run logs. Please review the diff before merging"
                " (auto-merge is only used when the repo variable HEALER_AUTO_MERGE is 'true').\n"
            )
            pr_proc = _run_gh(["pr", "create", "--base", "main", "--head", branch, "--title", pr_title, "--body", pr_body], check=False)
            pr_url = (pr_proc.stdout or "").strip()
            result["pr_url"] = pr_url
            auto_merge = os.environ.get("HEALER_AUTO_MERGE", "").strip().lower() == "true"
            result["auto_merge_enabled"] = auto_merge
            if auto_merge and review.get("approved") and pr_url:
                _run_gh(["pr", "merge", pr_url, "--auto", "--squash", "--delete-branch"], check=False)
                wf_file = WORKFLOW_TO_FILE.get(plan.workflow_name, "daily_short.yml")
                _run_gh(["workflow", "run", wf_file, "-f", "platforms=youtube"], check=False)
                result["merged_and_retriggered"] = wf_file
            return result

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
    parser = ArgumentParser(description="Autonomous Workflow Healer, PR Fix & Management Approver Agent.")
    parser.add_argument("--run-id", required=True, help="Failed GitHub Actions run ID.")
    parser.add_argument("--dry-run", action="store_true", help="Classify and diagnose without dispatching.")
    parser.add_argument("--report-path", type=Path, default=Path("tmp/healer_report.json"))
    parser.add_argument(
        "--only-scheduled",
        action="store_true",
        help="Skip runs that were not scheduled runs on main (used for automatic workflow_run triggers).",
    )
    args = parser.parse_args()

    ctx = fetch_run_context(args.run_id)
    allowed, skip_reason = (True, "")
    if args.only_scheduled:
        allowed, skip_reason = automatic_recovery_allowed(event=ctx.get("event", ""), head_branch=ctx["head_branch"])
    if not allowed:
        plan = RecoveryPlan(
            action="skip",
            reason=skip_reason,
            run_id=ctx["run_id"],
            workflow_name=ctx["workflow_name"],
            content_mode=infer_content_mode(ctx["workflow_name"]),
        )
    else:
        plan = classify_failure(
            run_id=ctx["run_id"],
            workflow_name=ctx["workflow_name"],
            log_text=ctx["log_text"],
            has_bundle_artifact=ctx["has_bundle_artifact"],
            already_recovered=ctx.get("already_recovered", False),
            youtube_already_published=ctx.get("youtube_already_published", False),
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
