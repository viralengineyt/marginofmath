"""Show amounts in captions the way people read them: "$24", not "twenty four dollars".

The voice is fed spelled-out numbers so it says them naturally, and the word timings come back spelled out too.
`merge_number_words` turns each run of number words (plus its unit) into one caption word that spans the run's
time, so the highlight still moves with the voice. Small bare counts ("two habits", "eight times") stay words.
"""
from __future__ import annotations

import re

_UNITS = {
    'zero': 0, 'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6, 'seven': 7, 'eight': 8,
    'nine': 9, 'ten': 10, 'eleven': 11, 'twelve': 12, 'thirteen': 13, 'fourteen': 14, 'fifteen': 15,
    'sixteen': 16, 'seventeen': 17, 'eighteen': 18, 'nineteen': 19,
}
_TENS = {'twenty': 20, 'thirty': 30, 'forty': 40, 'fifty': 50, 'sixty': 60, 'seventy': 70, 'eighty': 80, 'ninety': 90}
_SCALES = {'hundred': 100, 'thousand': 1_000, 'million': 1_000_000, 'billion': 1_000_000_000}
_NUMWORDS = set(_UNITS) | set(_TENS) | set(_SCALES)
_CURRENCY = {'dollar': '$', 'dollars': '$', 'buck': '$', 'bucks': '$', 'rupee': '₹', 'rupees': '₹', 'euro': '€',
             'euros': '€'}
_SUFFIX = {'percent': '%', 'cent': '¢', 'cents': '¢'}
_MEASURE = {'gram': 'g', 'grams': 'g', 'kilogram': 'kg', 'kilo': 'kg', 'liter': 'L', 'litre': 'L'}
_STOP = re.compile(r'[,.;:!?…”"\')\]]$')


def _bare(word: str) -> str:
    return re.sub(r"[^a-z\-]", '', str(word).casefold()).strip('-')


def _is_num(word: str) -> bool:
    parts = [p for p in _bare(word).split('-') if p]
    return bool(parts) and all(p in _NUMWORDS for p in parts)


def _to_int(words: list[str]) -> int | None:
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


def _ends_phrase(word: str) -> bool:
    return bool(_STOP.search(str(word).strip()))


def merge_number_words(marks: list[dict]) -> list[dict]:
    """[{word, start, end}] with spelled-out amounts merged into single digit words."""
    out: list[dict] = []
    i, n = 0, len(marks)
    while i < n:
        word = str(marks[i]['word'])
        low = _bare(word)
        parts = [p for p in low.split('-') if p]
        if len(parts) >= 2 and parts[-1] in _MEASURE and all(p in _NUMWORDS for p in parts[:-1]):
            # "four-hundred-gram" -> "400 g"
            value = _to_int(parts[:-1])
            if value is not None:
                tail = re.search(r'[^\w\-]+$', word.strip())
                out.append({**marks[i], 'word': f'{value:,} {_MEASURE[parts[-1]]}' + (tail.group(0) if tail else '')})
                i += 1
                continue
        j = i
        negative = False
        if low == 'minus' and i + 1 < n and _is_num(marks[i + 1]['word']) and not _ends_phrase(word):
            negative, j = True, i + 1
        lead_a = False
        if (_bare(marks[j]['word']) == 'a' and j + 1 < n and _bare(marks[j + 1]['word']) in ('hundred', 'thousand')
                and not _ends_phrase(marks[j]['word'])):
            lead_a, j = True, j + 1
        if not _is_num(marks[j]['word']):
            out.append(marks[i])
            i += 1
            continue
        whole: list[str] = ['one'] if lead_a else []
        decimals: list[str] = []
        k = j
        while k < n:
            tok = marks[k]['word']
            b = _bare(tok)
            if _is_num(tok):
                whole.extend(p for p in b.split('-') if p)
            elif b == 'and' and k + 1 < n and _is_num(marks[k + 1]['word']) and whole and whole[-1] in _SCALES:
                pass
            else:
                break
            k += 1
            if _ends_phrase(tok):
                break
        last = k - 1
        if (k < n and _bare(marks[k]['word']) == 'point' and not _ends_phrase(marks[last]['word'])
                and k + 1 < n and _bare(marks[k + 1]['word']) in _UNITS and _UNITS[_bare(marks[k + 1]['word'])] < 10):
            k += 1
            while k < n and _bare(marks[k]['word']) in _UNITS and _UNITS[_bare(marks[k]['word'])] < 10:
                decimals.append(str(_UNITS[_bare(marks[k]['word'])]))
                k += 1
                if _ends_phrase(marks[k - 1]['word']):
                    break
            last = k - 1
        unit = ''
        if k < n and not _ends_phrase(marks[last]['word']) and _bare(marks[k]['word']) in {**_CURRENCY, **_SUFFIX}:
            unit = _bare(marks[k]['word'])
            last = k
        cents = ''
        if unit in _CURRENCY and last + 1 < n and _is_num(marks[last + 1]['word']) and not _ends_phrase(marks[last]['word']):
            # "one dollar fifty" / "four dollars ninety-nine" is how the voice reads $1.50 / $4.99
            c_parts = [p for p in _bare(marks[last + 1]['word']).split('-') if p]
            c_val = _to_int(c_parts)
            if c_val is not None and 0 < c_val < 100 and not any(p in _SCALES for p in c_parts):
                cents = f'{c_val:02d}'
                last += 1
        value = _to_int(whole)
        if value is None or (not unit and not decimals and value < 10):
            out.append(marks[i])
            i += 1
            continue
        num = f'{value:,}' + (f".{''.join(decimals)}" if decimals else '') + (f'.{cents}' if cents else '')
        if unit in _CURRENCY:
            text = f'{_CURRENCY[unit]}{num}'
        elif unit:
            text = f'{num}{_SUFFIX[unit]}'
        else:
            text = num
        if negative:
            text = '-' + text
        tail = re.search(r'[^\w\-]+$', str(marks[last]['word']).strip())
        text += tail.group(0) if tail else ''
        out.append({**marks[i], 'word': text, 'start': marks[i]['start'], 'end': marks[last]['end']})
        i = last + 1
    return out
