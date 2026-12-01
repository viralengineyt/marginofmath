from pathlib import Path

uploader_path = Path("engine/agents/uploader_agent.py")
src = uploader_path.read_text(encoding="utf-8")

if "from datetime import datetime, timedelta, timezone" not in src:
    src = src.replace("import os\n", "from datetime import datetime, timedelta, timezone\nimport os\n", 1)

old_body = """    body = {
        'snippet': {
            'title': title,
            'description': description,
            'tags': tags,
            'categoryId': category_id,
        },
        'status': {
            'privacyStatus': 'private',
            'containsSyntheticMedia': contains_synth,
            'selfDeclaredMadeForKids': False,
        },
    }"""

new_body = """    buffer_minutes = max(15, int(theme_cfg.get('publishing', {}).get('schedule_buffer_minutes', 15)))
    publish_dt = datetime.now(timezone.utc) + timedelta(minutes=buffer_minutes)
    publish_at_iso = publish_dt.strftime('%Y-%m-%dT%H:%M:%SZ')

    body = {
        'snippet': {
            'title': title,
            'description': description,
            'tags': tags,
            'categoryId': category_id,
        },
        'status': {
            'privacyStatus': 'private',
            'publishAt': publish_at_iso,
            'containsSyntheticMedia': contains_synth,
            'selfDeclaredMadeForKids': False,
        },
    }"""

if old_body not in src:
    raise RuntimeError("Could not locate status block in engine/agents/uploader_agent.py")

src = src.replace(old_body, new_body, 1)
src = src.replace(
    "'publish_jitter_minutes': applied_jitter_min,",
    "'publish_jitter_minutes': applied_jitter_min,\n        'scheduled_publish_at_utc': publish_at_iso,",
    1,
)
uploader_path.write_text(src, encoding="utf-8")
print("Configured YouTube Data API uploads with status.publishAt (Scheduled visibility).")
