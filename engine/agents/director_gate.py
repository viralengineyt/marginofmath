"""Director / Loop-Back Gate checking runtime, safe-zones, head clearance, math, and palette contrast."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
import subprocess

from engine.agents.critic_agent import MAX_SHORT_TRAILING_SILENCE_MS, validate_script
from engine.agents.qa_agent import inspect_video
from engine.agents.script_memory import (
    DEFAULT_RECENT_SCRIPTS_PATH,
    extract_visual_fingerprint,
    load_recent_scripts,
)
from engine.agents.script_packaging_rules import has_banned_display_stamp, has_banned_meta_label, validate_ending_and_ctas
from engine.agents.strategy_store import DEFAULT_LEARNED_RULES_PATH, insert_before_perf_section
from engine.renderer.compositor import compute_finley_placement, stage_card_bounds
from engine.renderer.design_tokens import (
    boxes_overlap,
    ffmpeg_bin,
    get_palette,
    instagram_3_4_crop_box,
    shorts_safe_boxes,
    surface_tokens,
)
from engine.renderer.finley_rig import FEET_BOT_NORM, HEAD_TOP_NORM, HEIGHT as RIG_H, WIDTH as RIG_W

IST = timezone(timedelta(hours=5, minutes=30))


@dataclass
class GateResult:
    passed: bool
    failing_stage: str | None = None  # 'script' | 'director' | 'renderer' | None
    reasons: list[str] = field(default_factory=list)
    scope: str = 'Shorts'


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    cleaned = hex_color.lstrip('#')
    if len(cleaned) != 6:
        raise ValueError(f'Invalid hex color: {hex_color!r}')
    return tuple(int(cleaned[i:i + 2], 16) for i in (0, 2, 4))


def _relative_luminance(hex_color: str) -> float:
    def channel(c: int) -> float:
        s = c / 255.0
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = _hex_to_rgb(hex_color)
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast_ratio(hex_a: str, hex_b: str) -> float:
    """Compute WCAG 2.1 contrast ratio between two hex colors."""
    la, lb = _relative_luminance(hex_a), _relative_luminance(hex_b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def check_palette_contrast(theme_cfg: dict) -> list[str]:
    """Verify Warm Editorial Ivory (or comparison variant) contrast ratios on light and dark surfaces."""
    issues: list[str] = []
    pal = get_palette(theme_cfg)
    for req_key in ('bg', 'surface', 'ink', 'terracotta', 'teal', 'gold'):
        if req_key not in pal:
            issues.append(f'Missing required palette token {req_key!r}.')
    for surface in ('light', 'dark'):
        tok = surface_tokens(surface, theme_cfg)
        text_ratio = contrast_ratio(tok['text'], tok['bg'])
        if text_ratio < 4.5:
            issues.append(f'Primary text contrast too low on {surface} surface ({text_ratio:.2f} < 4.5).')
        num_ratio = contrast_ratio(tok['number'], tok['bg'])
        if num_ratio < 3.0:
            issues.append(f'Number contrast too low on {surface} surface ({num_ratio:.2f} < 3.0).')
        accent_ratio = contrast_ratio(tok['accent'], tok['bg'])
        if accent_ratio < 3.0:
            issues.append(f'Accent contrast too low on {surface} surface ({accent_ratio:.2f} < 3.0).')
    return issues


def check_safe_zones_and_finley(theme_cfg: dict, script_data: dict) -> list[str]:
    """Verify strict safe-zone separation and zero pill/header overlap on Finley's head across beats."""
    issues: list[str] = []
    boxes = shorts_safe_boxes(theme_cfg)
    ordered = [('header', boxes['header']), ('stage', boxes['stage']),
               ('timeline', boxes['timeline']), ('caption', boxes['caption'])]
    for i in range(len(ordered) - 1):
        name_a, box_a = ordered[i]
        name_b, box_b = ordered[i + 1]
        if boxes_overlap(box_a, box_b, pad=4):
            issues.append(f'Safe-zone overlap between {name_a} {box_a} and {name_b} {box_b}.')

    header = boxes['header']
    stage = boxes['stage']
    bounds = (header[0], header[2])
    canvas_w = int((theme_cfg.get('visuals') or {}).get('resolution', [1080, 1920])[0])
    canvas_center = canvas_w // 2
    safe_center = (bounds[0] + bounds[1]) // 2
    if abs(safe_center - canvas_center) > 24:
        issues.append(f'Safe-zone horizontal center {safe_center} is offset from canvas center {canvas_center}.')
    beats = script_data.get('beats') or []
    active_chart = None
    choices = beats[0].get('choices') if beats else None
    for idx, beat in enumerate(beats):
        role = beat.get('story_role')
        if beat.get('chart'):
            active_chart = beat['chart']
        chart = beat.get('chart') or (active_chart if role == 'payoff' else None)
        beat_choices = choices if idx < 2 else None
        fx, fy, size = compute_finley_placement(
            stage, bounds, chart, beat.get('bag_offers'),
            beat_choices, role, idx == 0, 0.5,
        )
        head_top = fy + round(size * HEAD_TOP_NORM)
        feet_bot = fy + round(size * FEET_BOT_NORM)
        if head_top <= header[3]:
            issues.append(f'Beat {idx} ({role}) Finley head_top={head_top} overlaps header_bottom={header[3]}.')
        if feet_bot > stage[3]:
            issues.append(f'Beat {idx} ({role}) Finley feet_bot={feet_bot} exceeds stage_bottom={stage[3]}.')
        if role == 'outro' or (idx == 0 and not beat.get('bag_offers') and not chart):
            center_x = (bounds[0] + bounds[1]) // 2
            if abs(fx - center_x) > 24:
                issues.append(f'Beat {idx} ({role}) Finley x={fx} is not horizontally centered around {center_x}.')
        elif fx > (bounds[0] + bounds[1]) // 2:
            issues.append(f'Beat {idx} ({role}) Finley x={fx} drifted out of lower-left safe zone.')
        if col_box := stage_card_bounds(stage, bounds, chart, beat.get('bag_offers'), beat_choices, is_hook=(idx == 0)):
            if boxes_overlap(col_box, header, pad=4):
                issues.append(f'Beat {idx} ({role}) card column {col_box} overlaps header {header}.')
            if boxes_overlap(col_box, boxes['caption'], pad=4):
                issues.append(f'Beat {idx} ({role}) card column {col_box} overlaps caption {boxes["caption"]}.')
            if isinstance(chart, dict) and chart.get('milestones') and boxes_overlap(col_box, boxes['timeline'], pad=4):
                issues.append(f'Beat {idx} ({role}) card column {col_box} overlaps timeline {boxes["timeline"]}.')
            half_w = round(size * RIG_W / RIG_H / 2)
            finley_box = (fx - half_w, head_top, fx + half_w, feet_bot)
            if boxes_overlap(finley_box, col_box, pad=8):
                issues.append(f'Beat {idx} ({role}) Finley box {finley_box} overlaps editorial card column {col_box}.')
    if (theme_cfg.get('visuals') or {}).get('instagram_3_4_safe'):
        w, h = (theme_cfg.get('visuals') or {}).get('resolution', [1080, 1920])
        ig_box = instagram_3_4_crop_box(int(w), int(h))
        for zone_name in ('header', 'stage', 'timeline', 'caption'):
            zb = boxes[zone_name]
            if zb[1] < ig_box[1] or zb[3] > ig_box[3]:
                issues.append(f'Zone {zone_name} {zb} clips outside Instagram 3:4 center-safe box {ig_box}.')
    return issues


def check_full_bleed_ivory_video(video_path: Path, theme_cfg: dict) -> str:
    """Verify full-bleed Warm Editorial Ivory coverage across all four outer corners (no dark/black bars)."""
    w, h = (theme_cfg.get('visuals') or {}).get('resolution', [1080, 1920])
    proc = subprocess.run(
        [
            ffmpeg_bin(), '-hide_banner', '-loglevel', 'error', '-i', str(video_path),
            '-vframes', '1', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-',
        ],
        capture_output=True, check=False,
    )
    expected = int(w) * int(h) * 3
    if proc.returncode != 0 or len(proc.stdout) < expected:
        return ''
    raw = proc.stdout
    for cx, cy in ((5, 5), (w - 6, 5), (5, h - 6), (w - 6, h - 6)):
        idx = (cy * int(w) + cx) * 3
        r, g, b = raw[idx], raw[idx + 1], raw[idx + 2]
        if r < 210 or g < 205 or b < 195:
            return f'Non-full-bleed edge pixel {(r, g, b)} at {(cx, cy)} (expected Warm Editorial Ivory).'
    return ''


_WORD_TOKEN_RE = re.compile(r"[a-z0-9']+", re.IGNORECASE)


def _unique_word_tokens(text: str) -> set[str]:
    return {tok for tok in _WORD_TOKEN_RE.findall((text or '').casefold()) if tok}


def _extract_chart_card_texts(chart: dict) -> list[str]:
    parts: list[str] = []
    for key in ('title', 'top_badge', 'delta_callout'):
        if isinstance(chart.get(key), str) and chart[key].strip():
            parts.append(chart[key])
    for eq in chart.get('equations') or []:
        if isinstance(eq, str) and eq.strip():
            parts.append(eq)
    for ms in chart.get('milestones') or []:
        if isinstance(ms, str) and ms.strip():
            parts.append(ms)
    for row in chart.get('rows') or []:
        if isinstance(row, dict):
            parts.append(str(row.get('label', '')))
            parts.append(str(row.get('value', '')))
    for item in chart.get('receipt') or []:
        if isinstance(item, dict):
            parts.append(str(item.get('label', '')))
            parts.append(str(item.get('value', '')))
    for card in chart.get('comparison_cards') or []:
        if isinstance(card, dict):
            for k in ('tag', 'title', 'result'):
                if isinstance(card.get(k), str):
                    parts.append(card[k])
            for st in card.get('steps') or []:
                if isinstance(st, dict):
                    parts.append(str(st.get('label', '')))
                    parts.append(str(st.get('value', '')))
    return parts


def check_spoken_commentary_density(
    script_data: dict,
    *,
    min_ratio: float = 1.8,
) -> list[str]:
    """Verify original spoken narration is substantial relative to on-screen card text (>=1.8x unique word ratio)."""
    if not isinstance(script_data, dict):
        return ['Script data must be a JSON object.']
    issues: list[str] = []

    scenes = script_data.get('scenes') or []
    if scenes and not script_data.get('beats'):
        all_spoken: set[str] = set()
        all_onscreen: set[str] = set()
        for idx, sc in enumerate(scenes):
            if not isinstance(sc, dict):
                continue
            sp_toks = _unique_word_tokens(str(sc.get('spoken_text') or ''))
            on_toks = _unique_word_tokens(f"{sc.get('heading', '')} {sc.get('evidence', '')}")
            all_spoken |= sp_toks
            all_onscreen |= on_toks
            if on_toks:
                ratio = len(sp_toks) / len(on_toks)
                if ratio < min_ratio:
                    issues.append(
                        f'Long-form scene {idx} spoken-to-onscreen unique word ratio {ratio:.2f}x '
                        f'is below {min_ratio:.1f}x; add original educational commentary instead of reading slide text.'
                    )
        if all_onscreen:
            overall_ratio = len(all_spoken) / len(all_onscreen)
            if overall_ratio < min_ratio:
                issues.append(
                    f'Long-form overall spoken-to-onscreen unique word ratio {overall_ratio:.2f}x '
                    f'is below {min_ratio:.1f}x.'
                )
        return issues

    beats = script_data.get('beats') or []
    all_spoken_b: set[str] = set()
    all_onscreen_b: set[str] = set()
    for idx, beat in enumerate(beats):
        if not isinstance(beat, dict):
            continue
        role = str(beat.get('story_role') or '')
        if role == 'pause':
            continue
        sp_toks = _unique_word_tokens(str(beat.get('spoken_text') or ''))
        card_parts: list[str] = []
        if isinstance(beat.get('badge_text'), str) and beat['badge_text'].strip():
            card_parts.append(beat['badge_text'])
        for c in beat.get('choices') or []:
            label = c.get('label', '') if isinstance(c, dict) else c
            if isinstance(label, str) and label.strip():
                card_parts.append(label)
        if isinstance(beat.get('chart'), dict):
            card_parts.extend(_extract_chart_card_texts(beat['chart']))
        on_toks = _unique_word_tokens(' '.join(card_parts))
        all_spoken_b |= sp_toks
        all_onscreen_b |= on_toks
        if role != 'hook' and on_toks and len(sp_toks) < len(on_toks):
            issues.append(
                f'Beat {idx} ({role}) unique spoken words ({len(sp_toks)}) cannot be fewer than '
                f'on-screen card words ({len(on_toks)}); deliver original narration beyond card labels.'
            )
    if all_onscreen_b:
        overall = len(all_spoken_b) / len(all_onscreen_b)
        if overall < min_ratio:
            issues.append(
                f'Short spoken-to-onscreen unique word ratio {overall:.2f}x is below {min_ratio:.1f}x '
                '(anti-template commentary density check).'
            )
    return issues


def check_visual_fingerprint_rotation(
    script_data: dict,
    recent_scripts: list[dict] | None,
    *,
    palette: str | None = None,
) -> str:
    """Block consecutive uploads from reusing the exact same (chart_archetype, finley_pose_sequence) pair."""
    if not recent_scripts:
        return ''
    cur_fp = extract_visual_fingerprint(script_data, palette=palette)
    cur_arch = str(cur_fp.get('chart_archetype') or '').strip()
    cur_poses = tuple(cur_fp.get('finley_pose_sequence') or [])
    if not cur_poses:
        return ''

    cur_fmt = 'longform' if (script_data.get('scenes') and not script_data.get('beats')) else 'short'
    for entry in reversed(recent_scripts):
        if not isinstance(entry, dict):
            continue
        fp = entry.get('visual_fingerprint')
        if not isinstance(fp, dict):
            continue
        entry_fmt = str(entry.get('format') or 'short')
        if entry_fmt != cur_fmt:
            continue
        prev_arch = str(fp.get('chart_archetype') or '').strip()
        prev_poses = tuple(str(p).strip() for p in (fp.get('finley_pose_sequence') or []) if str(p).strip())
        if prev_poses and (cur_arch, cur_poses) == (prev_arch, prev_poses):
            return (
                f'Visual fingerprint ({cur_arch}, {list(cur_poses)}) repeats the immediately preceding upload; '
                'rotate Finley pose sequence or chart archetype for YPP originality.'
            )
        break
    return ''


def evaluate_director_gate(
    theme_cfg: dict,
    script_data: dict,
    video_path: Path | None = None,
    *,
    check_media: bool = True,
    recent_scripts: list[dict] | None = None,
    recent_scripts_path: Path | None = None,
    ignore_fingerprint_history: bool = False,
) -> GateResult:
    """Run all Director gate checks and identify the single failing stage for selective loop-back."""
    if script_cfg := theme_cfg.get('script'):
        err = validate_script(
            script_cfg,
            script_data,
            story_mode=(script_data.get('story_arc') == 'everyday_45_55s'),
        )
        if err:
            return GateResult(passed=False, failing_stage='script', reasons=[err], scope='Shorts')

    beats = script_data.get('beats') or []
    full_text = ' '.join(
        [str(script_data.get('title', '')), str(script_data.get('description', ''))]
        + [str(b.get('spoken_text', '')) for b in beats]
    )
    closing = script_data.get('closing_line') or (beats[-1].get('spoken_text', '') if beats else '')
    if ending_err := validate_ending_and_ctas(closing, full_text, video_format='short'):
        return GateResult(passed=False, failing_stage='script', reasons=[ending_err], scope='Audio/Captions')

    if has_banned_meta_label(str(script_data.get('title', ''))) or has_banned_meta_label(str(script_data.get('description', ''))):
        return GateResult(
            passed=False, failing_stage='script',
            reasons=['Title or description contains banned meta-label ("LEDGER" / "VERIFIED" / "THE MATH" / "THE CATCH" / script-beat bar).'],
            scope='Shorts',
        )

    _bad_stage_tokens = frozenset({
        'HOOK', 'TRAP', 'MATH', 'PAYOFF', 'PAUSE', 'ESCALATION',
        'REVELATION', 'OUTRO', 'LEDGER', 'VERIFIED', 'THE MATH', 'THE CATCH',
    })
    for idx, beat in enumerate(beats):
        if beat.get('shot_recipe') in ('countdown-arc', 'stamp-slam'):
            return GateResult(
                passed=False, failing_stage='director',
                reasons=[f'Beat {idx} uses removed progress-ring/VERIFIED recipe {beat.get("shot_recipe")!r}.'],
                scope='Shorts',
            )
        for field in ('spoken_text', 'badge_text'):
            val = str(beat.get(field, ''))
            bad = has_banned_display_stamp(val) if field == 'badge_text' else has_banned_meta_label(val)
            if bad:
                return GateResult(
                    passed=False, failing_stage='script',
                    reasons=[f'Beat {idx} {field} contains banned meta-label ("LEDGER" / "VERIFIED" / "THE MATH" / "THE CATCH" / ACT/BEAT).'],
                    scope='Shorts',
                )
        for choice in (beat.get('choices') or []):
            if has_banned_display_stamp(str(choice)):
                return GateResult(
                    passed=False, failing_stage='script',
                    reasons=[f'Beat {idx} choice contains banned meta-label ("LEDGER" / "VERIFIED" / "THE MATH" / "THE CATCH").'],
                    scope='Shorts',
                )
        chart = beat.get('chart')
        if isinstance(chart, dict):
            for c_field in ('title', 'top_badge'):
                if has_banned_display_stamp(str(chart.get(c_field, ''))):
                    return GateResult(
                        passed=False, failing_stage='script',
                        reasons=[f'Beat {idx} chart {c_field} contains banned meta-label ("LEDGER" / "VERIFIED" / "THE MATH" / "THE CATCH").'],
                        scope='Shorts',
                    )
            bad_nodes = [
                m for m in (chart.get('milestones') or [])
                if str(m).strip().upper() in _bad_stage_tokens or has_banned_meta_label(str(m))
            ]
            if bad_nodes:
                return GateResult(
                    passed=False, failing_stage='director',
                    reasons=[f'Beat {idx} milestones expose internal script-stage or banned stamp labels {bad_nodes}.'],
                    scope='Shorts',
                )

    if density_issues := check_spoken_commentary_density(script_data):
        return GateResult(passed=False, failing_stage='script', reasons=density_issues, scope='Shorts')

    if not ignore_fingerprint_history:
        if recent_scripts is not None:
            fp_history = recent_scripts
        elif recent_scripts_path is not None:
            fp_history = load_recent_scripts(recent_scripts_path)
        elif DEFAULT_RECENT_SCRIPTS_PATH.exists():
            fp_history = load_recent_scripts(DEFAULT_RECENT_SCRIPTS_PATH)
        else:
            fp_history = []
        palette_name = (theme_cfg.get('visuals') or {}).get('palette_variant')
        if fp_err := check_visual_fingerprint_rotation(script_data, fp_history, palette=palette_name):
            return GateResult(passed=False, failing_stage='director', reasons=[fp_err], scope='Shorts')

    if zone_issues := check_safe_zones_and_finley(theme_cfg, script_data):
        return GateResult(passed=False, failing_stage='director', reasons=zone_issues, scope='Shorts')

    if palette_issues := check_palette_contrast(theme_cfg):
        return GateResult(passed=False, failing_stage='renderer', reasons=palette_issues, scope='Global')

    if check_media and video_path is not None:
        media_cfg = theme_cfg
        if script_data.get('story_arc') == 'everyday_45_55s' and theme_cfg.get('audio', {}).get('story_final_duration_sec'):
            media_cfg = dict(
                theme_cfg,
                audio=dict(theme_cfg['audio'], final_duration_sec=theme_cfg['audio']['story_final_duration_sec']),
            )
        ok, reason = inspect_video(video_path, media_cfg)
        if not ok:
            stage = 'script' if 'duration' in reason.lower() else 'renderer'
            return GateResult(passed=False, failing_stage=stage, reasons=[reason], scope='Shorts')
        if bleed_err := check_full_bleed_ivory_video(video_path, theme_cfg):
            return GateResult(passed=False, failing_stage='renderer', reasons=[bleed_err], scope='Shorts')
        if script_data.get('trailing_silence_ms') is not None:
            tail_ms = float(script_data['trailing_silence_ms'])
            if tail_ms > MAX_SHORT_TRAILING_SILENCE_MS:
                return GateResult(
                    passed=False,
                    failing_stage='renderer',
                    reasons=[f'Short trailing audio silence {tail_ms:.0f}ms exceeds {MAX_SHORT_TRAILING_SILENCE_MS:.0f}ms limit.'],
                    scope='Audio/Captions',
                )

    return GateResult(passed=True)


def record_learned_rule(
    trigger: str,
    rule: str,
    *,
    scope: str = 'Shorts',
    files: list[str] | None = None,
    rules_path: Path = DEFAULT_LEARNED_RULES_PATH,
) -> bool:
    """Append a recurring fix to config/learned_edit_rules.md BEFORE performance observations if not already present."""
    existing = rules_path.read_text(encoding='utf-8') if rules_path.exists() else '# @marginofmath Learned Edit Rules\n\n## Active Rules\n'
    normalized_rule = ' '.join(rule.strip().casefold().split())
    if normalized_rule in ' '.join(existing.casefold().split()):
        return False

    stamp = datetime.now(IST).strftime('%Y-%m-%d %H:%M IST')
    title = trigger.strip().rstrip('.')[:64]
    file_str = ', '.join(f'`{f}`' for f in (files or ['engine/agents/director_gate.py']))
    entry = (
        f'### {stamp} — {title}\n'
        f'- **Scope:** `{scope}`\n'
        f'- **Trigger / Symptom:** {trigger.strip()}\n'
        f'- **Permanent Rule:** {rule.strip()}\n'
        f'- **Files:** {file_str}'
    )
    rules_path.parent.mkdir(parents=True, exist_ok=True)
    updated = insert_before_perf_section(existing, entry)
    rules_path.write_text(updated, encoding='utf-8')
    return True
