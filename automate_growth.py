from pathlib import Path
import re


def write_file(rel_path: str, lines: list[str]) -> None:
    target = Path(rel_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")


def update_workflow_crons() -> None:
    wf_dir = Path(".github/workflows")
    if not wf_dir.exists():
        print("No .github/workflows directory found; skipping cron update.")
        return

    updated_any = False
    for yml_path in wf_dir.glob("*.yml"):
        raw = yml_path.read_text(encoding="utf-8")
        if "schedule:" in raw and "cron:" in raw:
            new_crons = "schedule:\n      - cron: '0 3 * * *'\n      - cron: '0 13 * * *'"
            patched = re.sub(
                r"schedule:\s*\n(?:\s*-\s*cron:\s*['\"][^'\"]+['\"]\s*\n?)+",
                new_crons + "\n",
                raw,
                count=1,
            )
            if patched != raw:
                yml_path.write_text(patched, encoding="utf-8")
                print(f"Updated 2x/day schedule (08:30 IST & 18:30 IST) in {yml_path}")
                updated_any = True

    if not updated_any:
        print("Checked workflows; no existing cron block replaced.")


def main() -> None:
    update_workflow_crons()

    uploader_path = Path("engine/agents/uploader_agent.py")
    if uploader_path.exists():
        src = uploader_path.read_text(encoding="utf-8")
        if "jitter_sleep_applied" not in src and "publish_and_cleanup" in src:
            helper_block = (
                "def _apply_upload_jitter(theme_cfg: dict) -> int:\n"
                "    pub = theme_cfg.get('publishing', {})\n"
                "    j_min = max(0, int(pub.get('jitter_min_minutes', 2)))\n"
                "    j_max = max(j_min, min(180, int(pub.get('jitter_max_minutes', 180))))\n"
                "    delay_min = random.randint(j_min, j_max)\n"
                "    if os.environ.get('GITHUB_ACTIONS') == 'true' and os.environ.get('SKIP_UPLOAD_JITTER') != '1':\n"
                "        cap_sec = min(delay_min * 60, 180 * 60)\n"
                "        if cap_sec > 0:\n"
                "            time.sleep(cap_sec)\n"
                "    return delay_min\n\n\n"
            )
            if "import time" not in src:
                src = src.replace("import os\n", "import os\nimport time\n", 1)
            src = src.replace("def publish_and_cleanup(", helper_block + "def publish_and_cleanup(", 1)
            src = src.replace(
                "    creds = Credentials(",
                "    applied_jitter_min = _apply_upload_jitter(theme_cfg)  # jitter_sleep_applied\n    creds = Credentials(",
                1,
            )
            src = src.replace(
                "'publish_jitter_minutes': random.randint(jitter_min, jitter_max),",
                "'publish_jitter_minutes': applied_jitter_min,",
                1,
            )
            uploader_path.write_text(src, encoding="utf-8")
            print("Added up-to-180-minute randomized upload jitter support to uploader_agent.py.")


if __name__ == "__main__":
    main()
