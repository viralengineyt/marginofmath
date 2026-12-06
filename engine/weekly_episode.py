"""Generate and render the weekly landscape edition (1920x1080 @ 24fps)."""
import argparse
import asyncio
from array import array
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import wave

from PIL import Image, ImageDraw
import yaml
from engine.agents.analytics_ingestion import ingest_youtube_analytics
from engine.agents.director_agent import direct
from engine.agents.script_memory import load_recent_scripts, record_recent_script
from engine.agents.script_packaging_rules import validate_packaging
from engine.agents.topic_agent import load_retention_context
from engine.llm_client import generate_json
from engine.renderer.audio_mixer import _caption_chunks, _synth_tts, mix_soundtrack, PacingError
from engine.renderer.closing import closing_line
from engine.renderer.design_tokens import (
    PALETTE,
    cubic_bezier_ease,
    draw_editorial_plate,
    draw_tracked_text,
    ffmpeg_bin,
    fit_font,
    load_mono_font,
    load_sans_font,
    micro_beat_slices,
    surface_tokens,
)
from engine.renderer.finley_rig import render_finley_rig
from engine.renderer.pilot_art import set_art
from engine.renderer.speech_graphics import bar_cue, cue_end, progress_bar

THEME = Path('config/themes/money_psychology')
HISTORY = Path('memory/longform.json')
FPS = 24
SAMPLES = 24000 // FPS


def draft(history, cfg, models, pacing_feedback=""):
    if not history:
        rows = json.loads((THEME / 'shipping_pilot/scenes.json').read_text(encoding='utf-8-sig'))
        return dict(
            title='Would You Spend $14 to Save $6 on Shipping?',
            description='Finley compares two receipts and finds the eight-dollar turning point.',
            tags=['free shipping', 'checkout math', 'Finley'],
            scenes=[dict(heading=h, evidence=e, spoken_text=s) for h, e, s in rows],
        )
    model = models['agents']['script']
    recent_scripts = load_recent_scripts()
    retention_ctx = load_retention_context()
    prompt = (THEME / 'longform_prompt.md').read_text() + '\nRecent episodes: ' + json.dumps([r['title'] for r in history[-40:]])
    if recent_scripts:
        prompt += '\nRecent scripts (avoid duplicating scenarios, opening hooks, or back-to-back key numbers): ' + json.dumps(
            [{'title': r.get('title'), 'hook_line': r.get('hook_line'), 'key_numbers': r.get('key_numbers')} for r in recent_scripts[-8:]],
            ensure_ascii=False,
        )
    if retention_ctx:
        prompt += '\nRetention insights: ' + json.dumps(retention_ctx, ensure_ascii=False)
    prompt += pacing_feedback
    for _ in range(3):
        episode = generate_json(prompt=prompt, model=model['primary'], fallback_model=model['fallback'], timeout_sec=120)
        if not isinstance(episode, dict):
            continue
        scenes = episode.get('scenes')
        if not isinstance(scenes, list) or not 8 <= len(scenes) <= 12:
            continue
        if not all(
            isinstance(s, dict)
            and all(isinstance(s.get(k), str) and s[k].strip() for k in ('heading', 'evidence', 'spoken_text'))
            and len(s['heading']) <= 28 and len(s['evidence']) <= 42
            for s in scenes
        ):
            continue
        if (not all(isinstance(episode.get(k), str) and episode[k].strip() for k in ('title', 'description'))
                or not isinstance(episode.get('tags'), list) or not all(isinstance(t, str) for t in episode['tags'])):
            continue
        if episode['title'].casefold() in {r['title'].casefold() for r in history} or not 400 <= sum(len(s['spoken_text'].split()) for s in scenes) <= 720:
            continue
        full_text = ' '.join(
            [episode['title'], episode['description']]
            + [f"{s['heading']} {s['evidence']} {s['spoken_text']}" for s in scenes]
        )
        packaging_error = validate_packaging(
            episode['title'],
            scenes[0]['spoken_text'],
            scenes[-1]['spoken_text'],
            full_text,
            require_hook_numbers=True,
        )
        if packaging_error:
            prompt += '\nCorrect this issue: ' + packaging_error
            continue
        review = generate_json(
            prompt=(
                'Independently recalculate every example and verify realistic consumer premises. '
                'Approve only accurate educational narration with a concrete numerical sentence-one hook, '
                'pain-point title matching script currency and numbers (never call +50% "doubles"), '
                'no repeated middle arithmetic recaps, no verbal subscribe outros, and one clean takeaway '
                'or single binary-choice ending without stacked CTAs or third-person phrasing. '
                'Return JSON with approved boolean and reason.\n' + json.dumps(episode)
            ),
            model=models['agents']['critic']['primary'], timeout_sec=100,
        )
        if review.get('approved') is True:
            return episode
        prompt += '\nCorrect this issue: ' + str(review.get('reason'))
    raise ValueError('No weekly episode passed review.')


def _lettering(draw, cfg, xy, text, size, width, color, money=False):
    font = fit_font(draw, cfg, text, size, width, mono=money)
    draw.text(xy, text, font=font, fill=color, anchor='lm')


def comparison_receipts(draw, cfg, scene, t, cues):
    left = [('Basket', '$30'), ('Delivery', '$6'), ('Total', '$36')]
    right = [('Basket', '$30'), ('Soap', '$14'), ('Delivery', '$0'), ('Total', '$44')]
    if scene in (8, 10):
        later = 14 if scene == 8 else 8
        left.append(('Both trips', f'${36 + later}'))
        right.append(('Both trips', '$44'))
    for x, title, rows in [(640, 'PAY DELIVERY', left), (1250, 'ADD THE SOAP', right)]:
        is_left = x == 640
        if scene == 4 and not is_left:
            continue
        if scene == 5 and is_left and t < cues['together']:
            continue
        light = draw_editorial_plate(draw, (x, 224, x + 544, 635), surface='light',
                                     radius=16, accent_bar=PALETTE['teal_on_light'])
        draw_tracked_text(draw, (x + 32, 282), title,
                          fit_font(draw, cfg, title, 34, 480),
                          light['text'], tracking=0.05, anchor='lm', uppercase=True)
        draw.line((x + 32, 329, x + 511, 329), fill=light['border'], width=2)
        for j, (label, value) in enumerate(rows):
            age = t - cues.get(label.lower(), 0) if scene in (4, 5) and not (scene == 5 and is_left) else 1.0
            if label == 'Both trips':
                age = t - cues['left_result' if is_left else 'right_result']
            if age <= 0:
                continue
            u = cubic_bezier_ease(age / 0.28)
            y = 368 + j * 56 + round(14 * (1.0 - u))
            val_col = light['number']
            if label in ('Total', 'Both trips'):
                val_col = light['gain'] if (scene == 8 and not is_left) or (scene == 4 and is_left) else light['text']
            _lettering(draw, cfg, (x + 32, y), label, 36, 292, light['muted'])
            draw.text((x + 510, y), value, font=load_mono_font(cfg, 40), anchor='rm', fill=val_col)


def _draw_dynamic_stage(draw, cfg, scene_idx, n_scenes, sub_idx, n_subs, sub_elapsed, s):
    """Render micro-beat progress and animated side-by-side comparison cards for any landscape scene."""
    dark = surface_tokens('dark')
    draw_tracked_text(draw, (1820, 94), f'BEAT {scene_idx + 1:02d}/{n_scenes:02d}',
                      load_mono_font(cfg, 24), dark['number'], tracking=0.05, anchor='rm', uppercase=True)
    seg_w = 48
    start_x = 1820 - n_subs * (seg_w + 8) + 8
    for k in range(n_subs):
        sx = start_x + k * (seg_w + 8)
        fill = PALETTE['teal'] if k <= sub_idx else dark['border']
        draw.rounded_rectangle((sx, 118, sx + seg_w, 126), radius=4, fill=fill)

    evidence = s['evidence'].strip()
    vs_match = re.match(r'^(.+?)\s+(?:versus|vs\.?)\s+(.+)$', evidence, re.IGNORECASE)
    if vs_match:
        left_txt, right_txt = vs_match.group(1).strip(), vs_match.group(2).strip()
        for idx, (cx, label, val) in enumerate(((640, 'OPTION A', left_txt), (1250, 'OPTION B', right_txt))):
            age = sub_elapsed - idx * 0.16
            if age < 0:
                continue
            u = cubic_bezier_ease(age / 0.28)
            dy = round(14 * (1.0 - u))
            draw_editorial_plate(draw, (cx, 250 + dy, cx + 544, 520 + dy), surface='dark',
                                 radius=18, accent_bar=PALETTE['gold'] if idx == 0 else PALETTE['teal'])
            draw_tracked_text(draw, (cx + 32, 304 + dy), label, load_sans_font(cfg, 26),
                              dark['number'] if idx == 0 else dark['accent'],
                              tracking=0.05, anchor='lm', uppercase=True)
            draw.text((cx + 272, 405 + dy), val,
                      font=fit_font(draw, cfg, val, 58, 480, mono=True),
                      fill=dark['text'], anchor='mm')
        return

    if sub_idx > 0 or scene_idx > 0:
        u = cubic_bezier_ease(sub_elapsed / 0.28)
        dy = round(12 * (1.0 - u))
        draw_editorial_plate(draw, (620, 260 + dy, 1820, 410 + dy), surface='dark',
                             radius=18, accent_bar=PALETTE['teal'], accent_side='left')
        draw_tracked_text(draw, (665, 302 + dy), f'KEY TAKEAWAY · {sub_idx + 1}/{n_subs}',
                          load_sans_font(cfg, 22), dark['number'], tracking=0.05, anchor='lm', uppercase=True)
        _lettering(draw, cfg, (665, 360 + dy), evidence, 44, 1110, dark['text'],
                   money=any(ch.isdigit() for ch in evidence))


def _draw_landscape_caption(draw, cfg, chunk, t):
    if not chunk:
        return
    timings = chunk.get('words') or []
    tokens = [w['word'] for w in timings] if timings else chunk.get('text', '').split()
    if not tokens:
        return
    font = load_sans_font(cfg, 40)
    gap = 14
    total_w = sum(draw.textlength(w, font=font) for w in tokens) + gap * max(0, len(tokens) - 1)
    cx = 1220
    x = cx - total_w / 2
    y = 995
    draw_editorial_plate(draw, (round(x - 28), y - 36, round(x + total_w + 28), y + 36),
                         surface='dark', radius=16)
    for word, timing in zip(tokens, timings or [None] * len(tokens)):
        w_len = draw.textlength(word, font=font)
        active = timing and timing['start'] <= t < timing['end']
        color = PALETTE['gold'] if active else PALETTE['light_ink']
        draw.text((x, y), word, font=font, fill=color, anchor='lm')
        x += w_len + gap


def _micro_pose_for_slice(scene_idx, n_scenes, sub_idx, n_subs, base_pose, slice_text=''):
    lower = slice_text.lower()
    if any(w in lower for w in ('wait', 'trap', 'extra', 'empty', 'cost', 'lost', 'backfire')):
        return 'stressed'
    if scene_idx == 0 and sub_idx == 0:
        return 'neutral'
    if scene_idx == n_scenes - 1 and sub_idx == n_subs - 1:
        return 'confident'
    cycle = ['looking_right', 'explaining', 'pointing_right', 'confident']
    return cycle[(scene_idx + sub_idx) % len(cycle)] if sub_idx > 0 else base_pose


def render(episode, cfg, models, work, output, pilot):
    beats = [dict(**s, scene=s['heading'], pose='explaining', camera_motion='steady') for s in episode['scenes']]
    shots = direct(cfg, models, beats, 'landscape')
    clips = []
    timings = []
    ff = ffmpeg_bin()
    for i, s in enumerate(shots):
        source = THEME / 'shipping_pilot' / f'{i}.flac'
        marks = []
        if not pilot or i in (2, 4, 5, 8, 10, 11):
            source = work / f'{i}.mp3'
            marks = asyncio.run(_synth_tts(s['spoken_text'], cfg['audio']['tts_voice'], '-5%', '+0Hz', source))
        raw = subprocess.check_output([ff, '-v', 'error', '-i', str(source), '-ar', '24000', '-ac', '1', '-f', 's16le', '-'])
        pcm = array('h', raw)
        frames = math.ceil(len(pcm) / SAMPLES) + FPS
        pcm.extend([0] * (frames * SAMPLES - len(pcm)))
        clips.append(pcm)
        timings.append(marks)
    if not 180 * 24000 <= sum(map(len, clips)) <= 240 * 24000:
        seconds = sum(map(len, clips)) / 24000
        words = sum(len(s['spoken_text'].split()) for s in shots)
        raise PacingError(f'Last narration measured {seconds:.1f}s. Target about {round(words * 207 / seconds)} words, including closing.')
    wav = work / 'voice.wav'
    with wave.open(str(wav), 'wb') as audio:
        audio.setparams((1, 2, 24000, 0, 'NONE', ''))
        for pcm in clips:
            audio.writeframes(pcm.tobytes())
    concat = work / 'weekly-concat.txt'
    concat.write_text("file 'voice.wav'\n", encoding='utf8')
    cues = []
    cursor = 0.0
    for index, clip in enumerate(clips):
        if index in (2, 4, 8):
            cues.append(dict(start=cursor, story_role='escalation' if index == 2 else 'revelation'))
        cursor += len(clip) / 24000
    mixed = work / 'weekly.m4a'
    mix_soundtrack(concat, mixed, '44100', cues, cursor, cfg['audio'].get('sound_design'))
    output.parent.mkdir(parents=True, exist_ok=True)
    args = [ff, '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', '1920x1080',
            '-r', str(FPS), '-i', '-', '-i', str(mixed), '-c:v', 'libx264', '-preset', 'veryfast',
            '-crf', '19', '-pix_fmt', 'yuv420p', '-c:a', 'copy', '-movflags', '+faststart', str(output)]
    clock = 0
    tie_hex = cfg['visuals'].get('accent_tie_hex', PALETTE['cobalt'])
    with subprocess.Popen(args, stdin=subprocess.PIPE) as encoder:
        for i, (s, pcm) in enumerate(zip(shots, clips)):
            scene = i if pilot else (2, 4, 5, 10)[i % 4]
            if pilot and i == 5:
                scene = 4
            bg = set_art(scene, 3)
            marks = timings[i]
            scene_dur = len(pcm) / 24000
            slices = micro_beat_slices(scene_dur, marks)
            chunks = _caption_chunks(s['spoken_text'], marks, 0.0, 0.0, scene_dur,
                                     cfg['audio'].get('caption_pause_sec', 0.24))
            pilot_cues = {name: cue_end(marks, phrase) for name, phrase in {
                'basket': 'basket thirty dollars',
                'delivery': 'delivery zero dollars' if i == 5 else 'delivery six dollars',
                'soap': 'soap fourteen dollars',
                'total': 'total forty four dollars' if i == 5 else 'total thirty six dollars',
                'left_result': 'fifty dollars' if i == 8 else 'both paths land at forty four',
                'right_result': 'nothing for soap' if i == 8 else 'both paths land at forty four',
                'together': 'look at them together',
            }.items()}
            start_bar = bar_cue(marks)
            d = ImageDraw.Draw(bg)
            _lettering(d, cfg, (76, 128), s['heading'], 92, 1280, PALETTE['ink'])
            draw_editorial_plate(d, (620, 680, 1820, 900), surface='dark',
                                 radius=18, accent_bar=PALETTE['gold'])
            revealed = bg.copy()
            _lettering(ImageDraw.Draw(revealed), cfg, (677, 790), s['evidence'], 76, 1090, PALETTE['gold'], True)

            prev_pose = shots[max(0, i - 1)]['pose']
            last_sub = -1
            pose_start_t = 0.0
            base_mark_t = marks[0]['start'] if marks else 0.0
            slice_texts = [
                ' '.join(m['word'] for m in marks if s0 <= (m['start'] - base_mark_t) < s1)
                for s0, s1 in slices
            ]
            for n in range(len(pcm) // SAMPLES):
                t = n / FPS
                sub_idx = next((si for si, (s0, s1) in enumerate(slices) if t < s1 or si == len(slices) - 1), 0)
                if sub_idx != last_sub:
                    if last_sub >= 0:
                        prev_pose = _micro_pose_for_slice(i, len(shots), last_sub, len(slices), s['pose'], slice_texts[last_sub])
                        pose_start_t = slices[sub_idx][0]
                    last_sub = sub_idx
                sub_elapsed = t - slices[sub_idx][0]
                target_pose = _micro_pose_for_slice(i, len(shots), sub_idx, len(slices), s['pose'], slice_texts[sub_idx])

                reveal_at = pilot_cues['total'] if pilot and i in (4, 5) else (0 if i == 0 else 1.0)
                if pilot and i in (8, 10):
                    reveal_at = max(pilot_cues['left_result'], pilot_cues['right_result'])
                frame = (revealed if t >= reveal_at else bg).copy()
                draw = ImageDraw.Draw(frame)
                if pilot and i in (4, 5, 8, 10):
                    comparison_receipts(draw, cfg, i, t, pilot_cues)
                else:
                    _draw_dynamic_stage(draw, cfg, i, len(shots), sub_idx, len(slices), sub_elapsed, s)
                progress_bar(frame, t, start_bar, (710, 445, 1360, 490))
                active_chunk = next((c for c in chunks if c['start'] <= t < c['end']), None)
                _draw_landscape_caption(draw, cfg, active_chunk, t)

                chunk = pcm[n * SAMPLES:(n + 1) * SAMPLES]
                amp = min(1, math.sqrt(sum(x * x for x in chunk) / SAMPLES) / 2700)
                blend = min(1.0, (t - pose_start_t) / 0.34)
                rig = render_finley_rig(
                    prev_pose, target_pose, blend, amp > .05, clock,
                    fps=FPS, pose_elapsed=t - pose_start_t, speech_energy=amp, tie_hex=tie_hex,
                )
                move = cubic_bezier_ease(t / 0.9)
                motion = s.get('camera_motion')
                scale = move if motion == 'zoom_in' else 1.0 - move if motion == 'zoom_out' else 0.0
                height = round(790 + 46 * scale)
                rig.thumbnail((540, height), Image.Resampling.LANCZOS)
                frame.paste(rig, (60, 1010 - rig.height), rig)
                encoder.stdin.write(frame.tobytes())
                clock += 1
        encoder.stdin.close()
        if encoder.wait():
            raise RuntimeError('Video encode failed')
    subprocess.run([ff, '-v', 'error', '-xerror', '-i', str(output), '-f', 'null', '-'], check=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--publish', action='store_true')
    args = parser.parse_args()
    cfg = yaml.safe_load((THEME / 'theme.yaml').read_text(encoding='utf8'))
    models = yaml.safe_load(Path('config/models.yaml').read_text())
    history = json.loads(HISTORY.read_text(encoding='utf8')) if HISTORY.exists() else []
    week = datetime.now(timezone.utc).strftime('%G-W%V')
    day = datetime.now(timezone.utc).weekday()
    slot = 'midweek' if day < 5 else 'weekend'
    if args.publish and any(r['week'] == week and r.get('slot', 'weekend') == slot for r in history):
        return
    ingest_youtube_analytics(longform_path=HISTORY)
    with TemporaryDirectory() as td:
        work = Path(td)
        output = (work if args.publish else Path('tmp')) / 'weekly-episode.mp4'
        feedback = ''
        for attempt in range(3):
            episode = draft(history, cfg, models, feedback)
            closing = closing_line(cfg['outro'], ' '.join(s['spoken_text'] for s in episode['scenes']))
            episode['scenes'][-1]['spoken_text'] += ' ' + closing
            try:
                render(episode, cfg, models, work, output, not history)
                if args.publish:
                    record_recent_script(episode, video_format='longform')
                break
            except PacingError as exc:
                if not history or attempt == 2:
                    raise
                feedback = '\nMeasured pacing correction: ' + str(exc)
        if args.publish:
            from engine.agents.uploader_agent import upload_video
            cfg['publishing']['description_hashtags'] = [
                t for t in cfg['publishing']['description_hashtags'] if t.casefold() != '#shorts'
            ]
            record = upload_video(output, episode, cfg, video_format='long')
            history.append(dict(**record, week=week, slot=slot))
            HISTORY.write_text(json.dumps(history, indent=2) + '\n', encoding='utf8')


if __name__ == '__main__':
    main()
