"""Render a Short with Remotion (remotion/ at the repo root) from the timeline the Python pipeline already built.

The Python side keeps everything it already owns: the script, fact checks, narration, timing, captions and QA.
This module turns that timeline into props for the Remotion composition, renders the picture, then masters the
audio and muxes the final MP4. It is switched on with SHORTS_RENDERER=remotion; any failure raises, and the
caller falls back to the Python renderer.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from engine.renderer.audio_mixer import _caption_chunks, speech_levels
from engine.renderer.design_tokens import ffmpeg_bin

REPO = Path(__file__).resolve().parents[2]
REMOTION_DIR = REPO / 'remotion'
RUN_SUBDIR = 'run'

COLOR_BLUE = '#2456D6'
COLOR_RED = '#E23B2E'


def enabled() -> bool:
    return os.environ.get('SHORTS_RENDERER', 'python').strip().lower() == 'remotion'


def retention_edit() -> bool:
    """Cold-open hook and punch-in cuts (remotion/src/components/Camera.tsx). SHORTS_RETENTION_EDIT=0 turns them off."""
    return (os.environ.get('SHORTS_RETENTION_EDIT') or '1').strip().lower() not in ('0', 'false', 'off', 'no')


# ---------------------------------------------------------------- numbers in words -> digits

_UNITS = {
    'zero': 0, 'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6, 'seven': 7, 'eight': 8,
    'nine': 9, 'ten': 10, 'eleven': 11, 'twelve': 12, 'thirteen': 13, 'fourteen': 14, 'fifteen': 15,
    'sixteen': 16, 'seventeen': 17, 'eighteen': 18, 'nineteen': 19,
}
_TENS = {'twenty': 20, 'thirty': 30, 'forty': 40, 'fifty': 50, 'sixty': 60, 'seventy': 70, 'eighty': 80, 'ninety': 90}
_SCALES = {'hundred': 100, 'thousand': 1000, 'million': 1_000_000, 'billion': 1_000_000_000}
_NUMWORD = set(_UNITS) | set(_TENS) | set(_SCALES)


def _words_to_int(words: list[str]) -> int | None:
    total, current = 0, 0
    for w in words:
        if w in _UNITS:
            current += _UNITS[w]
        elif w in _TENS:
            current += _TENS[w]
        elif w == 'hundred':
            current = max(1, current) * 100
        elif w in _SCALES:
            total += max(1, current) * _SCALES[w]
            current = 0
        else:
            return None
    return total + current


def digitize(text: str) -> str:
    """'a four-hundred-gram bag marked ten dollars' -> 'a 400 g bag marked $10'. Leaves other words alone."""
    tokens = re.findall(r"[A-Za-z]+|\d+(?:[.,]\d+)?|[^A-Za-z\d\s]|\s+", text)
    out: list[str] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        low = tok.lower()
        if low in _NUMWORD and not (low in _SCALES and not out):
            run, seps, j = [low], [], i + 1
            # number words may be joined by hyphens or spaces ("twenty-five", "four hundred")
            while j + 1 < len(tokens) and tokens[j] in ('-', ' ') and tokens[j + 1].lower() in _NUMWORD:
                run.append(tokens[j + 1].lower())
                seps.append(tokens[j])
                j += 2
            # "three hundred-gram portions" means 3 portions of 100 g, not 300 g: a space before a number
            # that is hyphenated to its unit splits the run
            hyph_unit = j + 1 < len(tokens) and tokens[j] == '-' and tokens[j + 1].isalpha()
            if hyph_unit and ' ' in seps:
                cut = len(seps) - seps[::-1].index(' ')
                head, tail = _words_to_int(run[:cut]), _words_to_int(run[cut:])
                if head is not None and tail is not None:
                    out.append(f'{head} × {tail}')
                    i = j
                    continue
            if run == ['one'] and not (j + 1 < len(tokens) and tokens[j + 1].lower() in ('dollar', 'percent', 'cent')):
                out.append(tok)
                i += 1
                continue
            value = _words_to_int(run)
            if value is None:
                out.append(tok)
                i += 1
                continue
            out.append(str(value))
            i = j
            continue
        out.append(tok)
        i += 1
    s = ''.join(out)
    s = re.sub(r'(\d+)[ -]percent\b', r'\1%', s, flags=re.I)
    s = re.sub(r'(\d+) (?:dollars?|bucks?) (\d{2})\b', lambda m: f'${m.group(1)}.{m.group(2)}', s, flags=re.I)
    s = re.sub(r'(\d+(?:\.\d+)?) (?:dollars?|bucks?)\b', r'$\1', s, flags=re.I)
    s = re.sub(r'(\d+) cents?\b', r'\1¢', s, flags=re.I)
    s = re.sub(r'(\d+)[ -]grams?\b', r'\1 g', s, flags=re.I)
    s = re.sub(r'(\d+)[ -]kilo(?:gram)?s?\b', r'\1 kg', s, flags=re.I)
    return s


_HAS_NUM = re.compile(r'\d|[$€£₹%¢]')


_SPLIT_WORDS = {'and', 'beside', 'right', 'while', 'until', 'so', 'but', 'than', 'because', 'which', 'unless', 'to'}


def number_notes(chunks: list[dict], spoken: str) -> list[dict]:
    """Short phrases of the narration that carry a number, rewritten with digits, timed to when they are said."""
    words = [w for c in chunks for w in (c.get('words') or [])]
    if not words:
        return []
    notes: list[dict] = []
    phrase: list[dict] = []

    def flush():
        if not phrase:
            return
        text = ' '.join(w['word'] for w in phrase).strip(' ,;:—-')
        note = _note_from(digitize(text))
        if note:
            notes.append({'start': round(phrase[0]['start'], 3), 'text': note})
        phrase.clear()

    for w in words:
        bare = re.sub(r'[^a-z]', '', w['word'].lower())
        if bare in _SPLIT_WORDS and phrase:
            flush()
        phrase.append(w)
        if re.search(r'[,.;:?!—]$', w['word']) or '—' in w['word']:
            flush()
    flush()
    # merge notes that start within a second of each other so the margin does not flicker
    merged: list[dict] = []
    for n in notes:
        if merged and n['start'] - merged[-1]['start'] < 1.0 and len(merged[-1]['text']) + len(n['text']) < 40:
            merged[-1]['text'] = f"{merged[-1]['text']}, {n['text']}"
        else:
            merged.append(n)
    return merged


def _note_from(text: str, limit: int = 34) -> str:
    """The stretch of a phrase from its first number to its last, plus a word or two of context."""
    toks = re.sub(r'\s+', ' ', text).strip().strip(' ,;:.!?—').split(' ')
    idx = [i for i, t in enumerate(toks) if _HAS_NUM.search(t)]
    if not idx:
        return ''
    a, b = idx[0], idx[-1] + 1
    # keep a unit word that belongs to the first number ("3 × 100 g" style tokens are already joined)
    while b < len(toks) and b - idx[-1] <= 2 and len(' '.join(toks[a:b + 1])) <= limit:
        b += 1
    while len(' '.join(toks[a:b])) > limit and b - a > 1:
        b -= 1
    core = ' '.join(toks[a:b]).strip(' ,;:—')
    return core[:1].upper() + core[1:]


# ---------------------------------------------------------------- timing helpers


def _estimate_word_timings(beat: dict, fps: int) -> list[dict]:
    """When the voice gave no word timings (offline voices), spread the words over the voiced frames."""
    spoken = str(beat.get('spoken_text') or '').strip()
    levels = beat.get('speech_levels') or []
    if not spoken or not levels:
        return []
    words = spoken.split()
    voiced = [1 if v > 0.06 else 0 for v in levels]
    total_voiced = sum(voiced)
    if total_voiced == 0:
        return []
    weights = [len(re.sub(r'[^A-Za-z0-9]', '', w)) + 1.5 for w in words]
    wsum = sum(weights)
    # cumulative voiced count per frame
    cum, acc = [], 0
    for v in voiced:
        acc += v
        cum.append(acc)

    def frame_at(target):
        lo, hi = 0, len(cum) - 1
        while lo < hi:
            mid = (lo + hi) // 2
            if cum[mid] < target:
                lo = mid + 1
            else:
                hi = mid
        return lo

    out, run = [], 0.0
    for w, wt in zip(words, weights):
        a = frame_at(run / wsum * total_voiced + 0.5)
        run += wt
        b = frame_at(run / wsum * total_voiced)
        out.append({'word': w, 'start': a / fps, 'end': max(a + 1, b) / fps})
    return out


def _chunks_for(beat: dict, fps: int) -> list[dict]:
    chunks = beat.get('caption_chunks') or []
    if chunks:
        return chunks
    est = _estimate_word_timings(beat, fps)
    if not est:
        return []
    speech_end = float(beat.get('voice_end') or beat['end']) - float(beat['start'])
    return _caption_chunks(str(beat.get('spoken_text') or ''), est, float(beat['start']), 0.0,
                           float(beat['start']) + speech_end)


def _num(value: str) -> float | None:
    m = re.search(r'-?\d[\d,]*(?:\.\d+)?', str(value or ''))
    if not m:
        return None
    try:
        return float(m.group(0).replace(',', ''))
    except ValueError:
        return None


def _delta_callout(chart: dict) -> str:
    explicit = str(chart.get('delta_callout') or '').strip()
    if explicit:
        return explicit
    rows = chart.get('rows') or []
    if len(rows) < 2:
        return ''
    a, b = _num(rows[0].get('value')), _num(rows[1].get('value'))
    if a is None or b is None or a == b:
        return ''
    sample = str(rows[0].get('value') or '')
    prefix = re.match(r'^\s*([$€£₹])', sample)
    diff = abs(a - b)
    decimals = 2 if ('.' in sample or diff < 10) and diff != int(diff) or '.' in sample else 0
    amount = f'{diff:,.{decimals}f}'
    title = str(chart.get('title') or '')
    per = re.search(r'\bper\b.*', title, flags=re.I)
    suffix = f' more {per.group(0).lower()}' if per else ' difference'
    if prefix:
        return f'{prefix.group(1)}{amount}{suffix}'
    if '%' in sample:
        return f'{amount}%{suffix}'
    return f'{amount}{suffix}'


def _chart_props(chart: dict | None) -> dict | None:
    if not isinstance(chart, dict) or not chart.get('rows'):
        return None
    return {
        'chartType': str(chart.get('chart_type') or 'versus_dossier'),
        'side': 'left' if str(chart.get('side') or 'right') == 'left' else 'right',
        'title': str(chart.get('title') or ''),
        'equations': [str(e) for e in (chart.get('equations') or [])][:3],
        'rows': [
            {'label': str(r.get('label') or ''), 'value': str(r.get('value') or ''), 'num': _num(r.get('value'))}
            for r in chart['rows'][:4]
            if isinstance(r, dict)
        ],
        'curveA': [float(v) for v in (chart.get('curve_a') or [])] or None,
        'curveB': [float(v) for v in (chart.get('curve_b') or [])] or None,
        'slices': [
            {'label': str(s.get('label') or ''), 'value': float(s.get('value') or 0), 'highlight': bool(s.get('highlight'))}
            for s in (chart.get('slices') or [])
            if isinstance(s, dict)
        ] or None,
        'deltaCallout': _delta_callout(chart),
    }


# ---------------------------------------------------------------- assets


def _export_finley(poses: list[str], run_dir: Path) -> dict:
    from engine.renderer.finley_rig import POSE_PARAMS, render_finley_rig

    out = {}
    target = (480, 760)
    for pose in dict.fromkeys(poses):
        name = pose if pose in POSE_PARAMS else 'neutral'
        files = {}
        for state, speaking, energy in (('closed', False, 0.0), ('open', True, 1.0)):
            img = render_finley_rig(name, name, 1.0, speaking, 0, speech_energy=energy)
            img = img.resize(target)
            path = run_dir / f'finley_{name}_{state}.png'
            img.save(path)
            files[state] = f'{RUN_SUBDIR}/{path.name}'
        out[pose] = files
    return out


def _font_ttf(run_dir: Path) -> Path | None:
    """Manim draws text with Pango, which wants a TTF: convert the bundled Kalam WOFF2 once."""
    src = REMOTION_DIR / 'public' / 'fonts' / 'kalam-latin-700-normal.woff2'
    dst = run_dir / 'Kalam-Bold.ttf'
    try:
        from fontTools.ttLib import TTFont  # type: ignore

        font = TTFont(str(src))
        font.flavor = None
        font.save(str(dst))
        return dst
    except Exception as exc:  # noqa: BLE001
        print(f'[Remotion] Kalam TTF not available for Manim ({exc}); Manim will use its default font.', flush=True)
        return None


MANIM_SCENE = r'''
import json
from manim import *

spec = json.loads(open("__SPEC__", encoding="utf-8").read())
FONT = spec.get('font') or ''
if spec.get('font_path'):
    import manimpango
    manimpango.register_font(spec['font_path'])

class Equations(Scene):
    def construct(self):
        lines = VGroup()
        for eq, res in spec['lines']:
            left = Text(eq, font=FONT, color=spec['blue'], weight=BOLD)
            right = Text('= ' + res, font=FONT, color=spec['red'], weight=BOLD) if res else VGroup()
            row = VGroup(left, right).arrange(RIGHT, buff=0.35)
            lines.add(row)
        lines.arrange(DOWN, aligned_edge=LEFT, buff=0.45)
        lines.scale_to_fit_width(config.frame_width * 0.96)
        if lines.height > config.frame_height * 0.92:
            lines.scale_to_fit_height(config.frame_height * 0.92)
        lines.to_edge(LEFT, buff=0.1)
        for row in lines:
            self.play(Write(row[0]), run_time=1.0)
            if len(row[1]):
                self.play(FadeIn(row[1], shift=RIGHT * 0.3, scale=1.2), run_time=0.45)
                self.play(Indicate(row[1], color=spec['red'], scale_factor=1.12), run_time=0.45)
        self.wait(0.4)
'''


def _render_manim_equations(chart: dict, run_dir: Path, fps: int) -> dict | None:
    eqs = chart.get('equations') or []
    rows = chart.get('rows') or []
    if not eqs or not _manim_available():
        return None
    lines = [[str(e).replace(' / ', ' ÷ '), str(rows[i]['value']) if i < len(rows) else ''] for i, e in enumerate(eqs[:3])]
    font_path = _font_ttf(run_dir)
    spec = {
        'lines': lines,
        'blue': COLOR_BLUE,
        'red': COLOR_RED,
        'font': 'Kalam' if font_path else '',
        'font_path': str(font_path) if font_path else '',
    }
    work = run_dir / 'manim'
    work.mkdir(parents=True, exist_ok=True)
    spec_path = work / 'spec.json'
    spec_path.write_text(json.dumps(spec), encoding='utf-8')
    scene_py = work / 'equations_scene.py'
    scene_py.write_text(MANIM_SCENE.replace('__SPEC__', str(spec_path)), encoding='utf-8')
    width_px, height_px = 1240, 200 + 170 * len(lines)
    cmd = [
        os.environ.get('MANIM_PYTHON') or sys.executable, '-m', 'manim', 'render',
        '-t', '--format', 'webm', '--fps', str(fps),
        '-r', f'{width_px},{height_px}',
        '--media_dir', str(work / 'media'),
        '--disable_caching', '-v', 'WARNING',
        str(scene_py), 'Equations',
    ]
    t0 = time.time()
    env = dict(os.environ)
    proc = subprocess.run(cmd, cwd=str(work), capture_output=True, text=True, timeout=240, env=env)
    if proc.returncode != 0:
        print(f'[Remotion] Manim equations skipped: {proc.stderr[-600:]}', flush=True)
        return None
    found = sorted((work / 'media').rglob('Equations.webm'))
    if not found:
        print('[Remotion] Manim produced no clip; using the built-in equations.', flush=True)
        return None
    clip = run_dir / 'manim_equations.webm'
    shutil.copyfile(found[-1], clip)
    still = run_dir / 'manim_equations_last.png'
    subprocess.run(
        [ffmpeg_bin(), '-y', '-v', 'error', '-c:v', 'libvpx-vp9', '-sseof', '-0.05', '-i', str(clip),
         '-frames:v', '1', str(still)],
        check=True,
    )
    dur = _probe_duration(clip)
    print(f'[Remotion] Manim equations clip ready ({dur:.2f}s, {time.time() - t0:.1f}s to render)', flush=True)
    return {
        'src': f'{RUN_SUBDIR}/{clip.name}',
        'still': f'{RUN_SUBDIR}/{still.name}',
        'durationSec': dur,
        'width': width_px,
        'height': height_px,
    }


def _manim_available() -> bool:
    python = os.environ.get('MANIM_PYTHON') or sys.executable
    try:
        proc = subprocess.run([python, '-c', 'import manim'], capture_output=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return False
    if proc.returncode != 0:
        print('[Remotion] Manim is not installed; using the built-in equations.', flush=True)
    return proc.returncode == 0


def _probe_duration(path: Path) -> float:
    ffprobe = shutil.which('ffprobe') or 'ffprobe'
    out = subprocess.run(
        [ffprobe, '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', str(path)],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    return float(out.splitlines()[0])


# ---------------------------------------------------------------- audio mastering


def master_and_mux(video: Path, audio: Path, out_mp4: Path) -> None:
    """Two-pass loudness normalisation to -14 LUFS with a true-peak ceiling, then mux with the picture.

    The approach (measure, normalise linearly, then an oversampled limiter so AAC inter-sample peaks stay under
    -1 dBTP) follows lemo-opuscar's core/render/mux.sh (https://github.com/lemomo-ai/lemo-opuscar, MIT).
    """
    ff = ffmpeg_bin()
    meas = subprocess.run(
        [ff, '-hide_banner', '-nostats', '-i', str(audio), '-af', 'loudnorm=I=-14:TP=-1.2:LRA=11:print_format=json',
         '-f', 'null', '-'],
        capture_output=True, text=True,
    )
    m = re.search(r'\{[^{}]*"input_i"[^{}]*\}', meas.stderr, flags=re.S)
    chain = 'anull'
    if m:
        j = json.loads(m.group(0))
        if all(re.match(r'^-?\d', str(j.get(k, ''))) for k in ('input_i', 'input_tp', 'input_lra', 'input_thresh', 'target_offset')):
            chain = (
                'loudnorm=I=-14:TP=-1.2:LRA=11'
                f":measured_I={j['input_i']}:measured_TP={j['input_tp']}:measured_LRA={j['input_lra']}"
                f":measured_thresh={j['input_thresh']}:offset={j['target_offset']}:linear=true"
                ',aresample=192000,alimiter=limit=0.832:attack=10:release=200:level=disabled:latency=1'
            )
    tmp = out_mp4.with_suffix('.part.mp4')
    subprocess.run(
        [ff, '-y', '-v', 'error', '-i', str(video), '-i', str(audio),
         '-filter_complex', f'[1:a]{chain},aresample=48000[a]',
         '-map', '0:v:0', '-map', '[a]', '-c:v', 'copy', '-c:a', 'aac', '-ar', '48000', '-ac', '2', '-b:a', '192k',
         '-movflags', '+faststart', '-shortest', str(tmp)],
        check=True,
    )
    tmp.replace(out_mp4)


# ---------------------------------------------------------------- main entry


def _run_quiet(cmd: list[str], cwd: Path, timeout: int) -> int:
    """Run the Remotion CLI, keeping its per-frame progress lines out of the log except every 10%."""
    proc = subprocess.Popen(cmd, cwd=str(cwd), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    assert proc.stdout is not None
    deadline = time.time() + timeout
    last_pct = -10
    tail: list[str] = []
    for line in proc.stdout:
        line = line.rstrip()
        m = re.match(r'^(Rendered|Encoded) (\d+)/(\d+)', line)
        if m:
            pct = int(m.group(2)) * 100 // max(1, int(m.group(3)))
            if m.group(1) == 'Rendered' and pct >= last_pct + 10:
                last_pct = pct - pct % 10
                print(f'[Remotion] {line}', flush=True)
            continue
        if 'memory amounts' in line or 'Memory reported' in line or 'docker run' in line or 'lower amount of memory' in line:
            continue
        if line.startswith('Bundling') and not line.endswith('100%'):
            continue
        print(f'[Remotion] {line}', flush=True)
        tail = (tail + [line])[-40:]
        if time.time() > deadline:
            proc.kill()
            raise RuntimeError('remotion render timed out')
    return proc.wait()


def _series_props(script_data: dict) -> dict | None:
    """Part label and Part 1's on-screen "Part 2 next" line (engine/agents/series.py)."""
    series = script_data.get('series') if isinstance(script_data.get('series'), dict) else None
    if not series or series.get('part') not in (1, 2):
        return None
    return {'part': int(series['part']), 'nextPart': str(series.get('next_part') or '') if series['part'] == 1 else ''}


def build_props(script_data: dict, beats: list[dict], duration: float, theme_cfg: dict, work_dir: Path,
                run_dir: Path) -> dict:
    fps = int(theme_cfg['visuals']['fps'])
    w, h = theme_cfg['visuals']['resolution']
    captions: list[dict] = []
    beat_props: list[dict] = []
    for b in beats:
        chunks = _chunks_for(b, fps)
        captions.extend(
            {
                'text': c['text'], 'start': c['start'], 'end': c['end'],
                'words': [{'word': x['word'], 'start': x['start'], 'end': x['end']} for x in (c.get('words') or [])],
                'isMarginRule': bool(c.get('is_margin_rule')),
            }
            for c in chunks
        )
        choices = b.get('choices') if isinstance(b.get('choices'), list) else []
        beat_props.append({
            'role': str(b.get('story_role') or ''),
            'start': float(b['start']),
            'end': float(b['end']),
            'voiceStart': float(b.get('voice_start') or b['start']),
            'voiceEnd': float(b.get('voice_end') or b['end']),
            'spoken': str(b.get('spoken_text') or ''),
            'badge': str(b.get('badge_text') or ''),
            'pose': str(b.get('pose') or 'neutral'),
            'choices': [str(c) for c in choices][:2],
            'chart': _chart_props(b.get('chart')),
            'levels': [round(float(v), 3) for v in (b.get('speech_levels') or [])],
            'rhythm': [float(r) for r in (b.get('rhythm_beats') or [])],
            'notes': number_notes(chunks, str(b.get('spoken_text') or '')),
        })
    closing = str(script_data.get('closing_line') or script_data.get('margin_rule') or '').strip()
    rule = re.sub(r'^\s*margin\s+rule\s*:?\s*', '', closing, flags=re.I)
    loop = ''
    if '—' in rule:
        rule, loop = rule.rsplit('—', 1)
    else:
        # A spoken loop bridge like ", because" belongs under the card, not inside the handwritten rule.
        tail = re.search(r',\s*(because|since|unless|until|before|so)\s*$', rule, re.IGNORECASE)
        if tail:
            rule, loop = rule[:tail.start()], tail.group(1)
    rule = rule.strip().rstrip(',;')
    rule = rule[:1].upper() + rule[1:]
    levels_file = work_dir / 'outro_levels.json'
    outro_levels = json.loads(levels_file.read_text(encoding='utf-8')) if levels_file.exists() else []
    outro_start = float(beats[-1]['end'])
    rule_timing: dict = {}
    marks_file = work_dir / 'outro_marks.json'
    try:
        marks = json.loads(marks_file.read_text(encoding='utf-8')) if marks_file.exists() else []
    except (OSError, json.JSONDecodeError):
        marks = []
    if marks:
        norm = [re.sub(r'[^\w]', '', str(m.get('word', '')).casefold()) for m in marks]
        first = next((i + 2 for i in range(len(norm) - 1) if norm[i] == 'margin' and norm[i + 1] == 'rule'), 0)
        if first < len(marks):
            rule_timing = {
                'ruleStart': round(outro_start + float(marks[first]['start']), 4),
                'ruleEnd': round(outro_start + float(marks[-1]['end']), 4),
            }
    poses = [p['pose'] for p in beat_props] + ['confident_rule', 'confident', 'neutral']
    from engine.agents import two_paths

    two = two_paths.render_props(script_data, beats, [w for c in captions for w in c['words']])
    if two:
        # the two-paths template also shows Finley pointing at the lane he picks and cheering it on
        poses += ['pointing_left', 'pointing_right', 'welcoming_open_hands', 'thinking']
    return {
        'format': 'two_paths' if two else 'classic',
        'twoPaths': two,
        'fps': fps,
        'width': int(w),
        'height': int(h),
        'durationSec': round(float(duration), 4),
        'title': str(script_data.get('title') or ''),
        'audio': f'{RUN_SUBDIR}/audio.m4a',
        'beats': beat_props,
        'captions': captions,
        'outro': {
            'start': outro_start,
            'end': float(duration),
            'ruleText': rule,
            'loopText': loop.strip().rstrip('.'),
            'levels': [round(float(v), 3) for v in outro_levels],
            **rule_timing,
        },
        'finley': _export_finley(poses, run_dir),
        'manim': {},
        'edit': {'camera': retention_edit(), 'coldOpen': retention_edit()},
        'series': _series_props(script_data),
    }


def render(script_data: dict, beats: list[dict], duration: float, theme_cfg: dict, work_dir: Path,
           mixed_audio: Path, out_mp4: Path) -> dict:
    """Render the Short with Remotion. Returns the props used (for telemetry). Raises on any failure."""
    if not (REMOTION_DIR / 'node_modules').exists():
        raise RuntimeError('remotion/node_modules is missing (run npm ci in remotion/)')
    t0 = time.time()
    run_dir = REMOTION_DIR / 'public' / RUN_SUBDIR
    if run_dir.exists():
        shutil.rmtree(run_dir)
    run_dir.mkdir(parents=True)
    shutil.copyfile(mixed_audio, run_dir / 'audio.m4a')
    props = build_props(script_data, beats, duration, theme_cfg, work_dir, run_dir)
    chart_beat = next((b for b in beats if isinstance(b.get('chart'), dict) and b['chart'].get('equations')), None)
    if chart_beat is not None and os.environ.get('SHORTS_MANIM', '1') != '0':
        clip = _render_manim_equations(chart_beat['chart'], run_dir, props['fps'])
        if clip:
            props['manim']['equations'] = clip
    (run_dir / 'props.json').write_text(json.dumps(props), encoding='utf-8')
    (work_dir / 'remotion_props.json').write_text(json.dumps(props, indent=1), encoding='utf-8')

    picture = work_dir / 'remotion_picture.mp4'
    npx = shutil.which('npx') or 'npx'
    cmd = [
        npx, 'remotion', 'render', 'src/index.ts', 'MarginShort', str(picture),
        '--muted', '--codec=h264', '--crf=18', '--image-format=jpeg', '--jpeg-quality=92',
        '--log=warn',
    ]
    browser = os.environ.get('REMOTION_BROWSER_EXECUTABLE')
    if browser:
        cmd.append(f'--browser-executable={browser}')
    concurrency = os.environ.get('REMOTION_CONCURRENCY')
    if concurrency:
        cmd.append(f'--concurrency={concurrency}')
    print(f'[Remotion] Rendering {props["durationSec"]:.2f}s at {props["fps"]} fps...', flush=True)
    rc = _run_quiet(cmd, REMOTION_DIR, timeout=60 * 40)
    if rc != 0 or not picture.exists():
        raise RuntimeError(f'remotion render failed ({rc})')
    master_and_mux(picture, mixed_audio, out_mp4)
    print(f'[Remotion] Short ready in {time.time() - t0:.1f}s: {out_mp4}', flush=True)
    return props
