"""Word-triggered motion graphics, composed in memory at render time."""
import re
from PIL import ImageDraw


from engine.renderer.design_tokens import get_palette


def tokens(word):
    return re.findall(r"[a-z0-9]+", word.casefold())


def cue_end(marks, phrase):
    words = [(token, mark['end']) for mark in marks for token in tokens(mark['word'])]
    needle = tokens(phrase)
    for i in range(len(words)-len(needle)+1):
        if needle and [w for w,_ in words[i:i+len(needle)]] == needle:
            return words[i+len(needle)-1][1]
    return float('inf')


def progress_bar(image, t, start, box, theme_cfg=None):
    if t <= start:
        return
    pal = get_palette(theme_cfg)
    left, top, right, bottom = box
    u = min(1., (t-start)/.35)
    top += round((1-u)**3*18)
    width = round((right-left)*(1-(1-u)**3))
    d = ImageDraw.Draw(image)
    radius = (bottom-box[1])//2
    d.rounded_rectangle((left,top,left+width,top+2*radius),radius,fill=pal['surface_alt'])
    fill = round((right-left)*.78*(1-(1-min(1.,(t-start)/1.2))**3))
    if fill>4:
        d.rounded_rectangle((left+2,top+2,left+fill,top+2*radius-2),radius,fill=pal['teal'])


def bar_cue(marks):
    return min(cue_end(marks,p) for p in ('progress bar','little bar','shipping bar'))
