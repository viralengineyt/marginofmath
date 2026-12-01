from pathlib import Path
import re

WORKFLOW = Path(__file__).resolve().parent / ".github/workflows/daily_short.yml"
SCHEDULE = """  schedule:
    - cron: '30 2 * * *'
    - cron: '30 10 * * *'
    - cron: '30 18 * * *'
"""
SCHEDULE_BLOCK = re.compile(r"(?m)^  schedule:[ \t]*\n(?: {4,}-[ \t]*cron:[^\n]*\n)+")


def main() -> None:
    raw = WORKFLOW.read_text(encoding="utf-8")
    updated, count = SCHEDULE_BLOCK.subn(SCHEDULE, raw)
    if count != 1:
        raise RuntimeError("Expected exactly one schedule block in the Daily Automated Short workflow.")
    if updated != raw:
        WORKFLOW.write_text(updated, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
