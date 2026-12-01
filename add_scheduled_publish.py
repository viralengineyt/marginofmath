from pathlib import Path
import re

uploader_path = Path("engine/agents/uploader_agent.py")
src = uploader_path.read_text(encoding="utf-8")

if "from datetime import datetime, timedelta, timezone" not in src:
    src = "from datetime import datetime, timedelta, timezone\n" + src

if "publishAt" in src:
    print("status.publishAt is already configured in uploader_agent.py.")
else:
    match = re.search(r"^([ \t]*)(['\"])privacyStatus\2\s*:\s*(['\"])private\3\s*,?", src, re.MULTILINE)
    if not match:
        print("Could not find privacyStatus='private' automatically. Current lines containing 'privacy' or 'status':")
        for idx, line in enumerate(src.splitlines(), 1):
            if "privacy" in line or "status" in line:
                print(f"{idx}: {line}")
        raise SystemExit(1)

    indent = match.group(1)
    q = match.group(2)
    replacement = (
        f"{indent}{q}privacyStatus{q}: {q}private{q},\n"
        f"{indent}{q}publishAt{q}: (datetime.now(timezone.utc) + timedelta(minutes=15)).strftime({q}%Y-%m-%dT%H:%M:%SZ{q}),"
    )
    src = src[: match.start()] + replacement + src[match.end() :]
    uploader_path.write_text(src, encoding="utf-8")
    print("Updated uploader_agent.py: uploads will now appear as Scheduled (+15m buffer) and auto-publish.")
