from pathlib import Path
import re


def main() -> None:
    wf_dir = Path(".github/workflows")
    for yml_path in wf_dir.glob("*.yml"):
        raw = yml_path.read_text(encoding="utf-8")
        if "schedule:" in raw and "cron:" in raw:
            # 02:30 UTC (08:00 IST), 10:30 UTC (16:00 IST), 18:30 UTC (00:00 IST)
            new_crons = (
                "schedule:\n"
                "      - cron: '30 2 * * *'\n"
                "      - cron: '30 10 * * *'\n"
                "      - cron: '30 18 * * *'"
            )
            patched = re.sub(
                r"schedule:\s*\n(?:\s*-\s*cron:\s*['\"][^'\"]+['\"]\s*\n?)+",
                new_crons + "\n",
                raw,
                count=1,
            )
            if patched != raw:
                yml_path.write_text(patched, encoding="utf-8")
                print(f"Set 3x/day schedule (08:00, 16:00, 00:00 IST) in {yml_path}")

    uploader_path = Path("engine/agents/uploader_agent.py")
    if uploader_path.exists():
        src = uploader_path.read_text(encoding="utf-8")
        src = src.replace("min(180, int(pub.get('jitter_max_minutes', 180)))", "min(60, int(pub.get('jitter_max_minutes', 60)))")
        src = src.replace("int(theme_cfg.get('publishing', {}).get('jitter_max_minutes', 180))", "60")
        uploader_path.write_text(src, encoding="utf-8")
        print("Adjusted jitter cap to 60 minutes so 3x/day slots never overlap.")


if __name__ == "__main__":
    main()
