"""Render the landscape pilot from checked-in narration and procedural art."""
import json
import math
import shutil
import subprocess
import sys
import tempfile
import wave
import yaml
from engine.agents.director_agent import direct
from array import array
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from engine.renderer.pilot_art import set_art, slip, font, CREAM, GOLD
from engine.renderer.finley_rig import render_finley_rig

ASSETS = Path('config/themes/money_psychology/shipping_pilot')
FPS = 15
INK, PAPER, GREEN = '#223932', '#fff8e8', '#bfe2af'


def render(output):
    ff = shutil.which('ffmpeg')
    if not ff:
        import imageio_ffmpeg
        ff = imageio_ffmpeg.get_ffmpeg_exe()
    scenes = json.loads((ASSETS / 'scenes.json').read_text(encoding='utf-8-sig'))
    fonts = {n: ImageFont.load_default(size=n) for n in (13, 16, 20, 26, 35, 44)}
    poses = ['thinking','confident','neutral','looking_right','pointing_right','stressed','thinking','explaining','pointing_right','thinking','explaining','confident']
    theme = yaml.safe_load((ASSETS.parent / 'theme.yaml').read_text(encoding='utf8'))
    models = yaml.safe_load(Path('config/models.yaml').read_text(encoding='utf8'))
    shots = direct(theme, models, [dict(spoken_text=row[2], scene=row[0], pose=pose, camera_motion='steady')
                                   for row, pose in zip(scenes, poses, strict=True)], 'landscape')
    poses = [s['pose'] for s in shots]
    frames = []
    sound = bytearray()
    for i, _ in enumerate(scenes):
        pcm = subprocess.check_output([ff, '-v', 'error', '-i', str(ASSETS / f'{i}.flac'), '-f', 's16le', '-ac', '1', '-ar', '24000', '-'])
        samples = array('h', pcm)
        count = math.ceil(len(samples) / 1600) + (24 if i in (0,5,9,10) else 14)
        frames.append((samples, count))
        sound.extend(pcm + bytes(count * 3200 - len(pcm)))
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as td:
        wav = Path(td) / 'voice.wav'
        with wave.open(str(wav), 'wb') as stream:
            stream.setparams((1, 2, 24000, 0, 'NONE', ''))
            stream.writeframes(sound)
        cmd = [ff, '-v','error','-y','-f','rawvideo','-pix_fmt','rgb24','-s','640x360','-r',str(FPS),'-i','-','-i',str(wav),'-c:v','libx264','-pix_fmt','yuv420p','-preset','veryfast','-c:a','aac','-movflags','+faststart',str(output)]
        with subprocess.Popen(cmd, stdin=subprocess.PIPE) as proc:
            clock = 0
            for i, (samples, count) in enumerate(frames):
                for n in range(count):
                    time = n / FPS
                    ease = 1 - (1-min(1,time/shots[i].get('transition_sec', .6)))**3
                    im = set_art(i).copy()
                    d = ImageDraw.Draw(im)
                    dark = i in (0,5,8,10)
                    color = CREAM if dark else INK
                    title, line, _ = scenes[i]
                    d.text((24,18),title,font=font(38),fill=color)
                    chunk = samples[n*1600:(n+1)*1600]
                    energy = min(1,(sum(v*v for v in chunk)/max(1,len(chunk)))**.5/2700)
                    rig = render_finley_rig(poses[max(0,i-1)],poses[i],ease,energy>.05,clock,fps=FPS,pose_elapsed=time,speech_energy=energy)
                    height = 240 if i in (4,5,8,10) else 290
                    rig.thumbnail((210,height),Image.Resampling.LANCZOS)
                    im.paste(rig,(32,70),rig)
                    shift = round((1-ease)*22)
                    if i in (4,5,8,10):
                        left = [('Basket','$30'),('Delivery','$6'),('Today','$36')]
                        right = [('Basket','$30'),('Soap','$14'),('Today','$44')]
                        if i in (8,10):
                            left += [('Later','$14' if i==8 else '$8'),('Both trips','$50' if i==8 else '$44')]
                            right += [('Later','$0'),('Both trips','$44')]
                        visible = max(1,round(len(left)*min(1,.25+time/(count/FPS*.65))))
                        slip(d,210,87+shift,183,'PAY DELIVERY',left[:visible])
                        if i != 4: slip(d,412,76+shift,193,'ADD THE SOAP',right[:visible])
                    else:
                        d.rounded_rectangle((220,123,362,210),radius=5,fill='#193f40')
                        stamp=['$6','Finley','$30','+$14','','','Empty','$14','','$5','','The list'][i]
                        d.text((291,167),stamp,font=font(32),anchor='mm',fill=GOLD)
                    if time>.7 or i==0:
                        d.rectangle((200,289,640,360),fill='#153638')
                        d.rectangle((200,289,205,360),fill=GOLD)
                        d.text((219,313),line,font=font(22),fill=CREAM)
                    motion = shots[i]['camera_motion']
                    if motion != 'steady':
                        progress = min(1., time/1.3)
                        progress = progress*progress*(3-2*progress)
                        crop = round(5*(progress if motion=='zoom_in' else 1-progress))
                        im = im.resize(im.size, Image.Resampling.BICUBIC, box=(crop,crop,640-crop,360-crop))
                    proc.stdin.write(im.tobytes())
                    clock+=1
            proc.stdin.close()
            if proc.wait(): raise RuntimeError('Pilot encoding failed')


if __name__ == '__main__':
    render(Path(sys.argv[1]))
