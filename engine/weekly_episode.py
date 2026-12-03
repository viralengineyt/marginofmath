"""Generate and render the weekly landscape edition."""
import argparse
import asyncio
from array import array
from datetime import datetime, timezone
from functools import lru_cache
import json
import math
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import wave

from PIL import Image, ImageDraw, ImageFont
import yaml
from engine.agents.director_agent import direct
from engine.agents.uploader_agent import upload_video
from engine.llm_client import generate_json
from engine.renderer.audio_mixer import _synth_tts, mix_soundtrack, PacingError
from engine.renderer.closing import closing_line
from engine.renderer.speech_graphics import bar_cue, cue_end, progress_bar
from engine.renderer.finley_rig import render_finley_rig
from engine.renderer.pilot_art import set_art

THEME = Path('config/themes/money_psychology')
HISTORY = Path('memory/longform.json')
FPS = 24
SAMPLES = 24000 // FPS


def draft(history, cfg, models, pacing_feedback=""):
    if not history:
        rows = json.loads((THEME/'shipping_pilot/scenes.json').read_text(encoding='utf-8-sig'))
        return dict(title='Would You Spend $14 to Save $6 on Shipping?', description='Finley compares two receipts and finds the eight-dollar turning point.', tags=['free shipping','checkout math','Finley'], scenes=[dict(heading=h,evidence=e,spoken_text=s) for h,e,s in rows])
    model = models['agents']['script']
    prompt = (THEME/'longform_prompt.md').read_text() + '\nRecent episodes: ' + json.dumps([r['title'] for r in history[-40:]])
    prompt += pacing_feedback
    for _ in range(3):
        episode = generate_json(prompt=prompt, model=model['primary'], fallback_model=model['fallback'], timeout_sec=120)
        if not isinstance(episode, dict):
            continue
        scenes = episode.get('scenes')
        if not isinstance(scenes,list) or not 8 <= len(scenes) <= 12:
            continue
        if not all(isinstance(s,dict) and all(isinstance(s.get(k),str) and s[k].strip() for k in ('heading','evidence','spoken_text')) and len(s['heading'])<=28 and len(s['evidence'])<=42 for s in scenes):
            continue
        if not all(isinstance(episode.get(k),str) and episode[k].strip() for k in ('title','description')) or not isinstance(episode.get('tags'),list) or not all(isinstance(t,str) for t in episode['tags']):
            continue
        if episode['title'].casefold() in {r['title'].casefold() for r in history} or not 400<=sum(len(s['spoken_text'].split()) for s in scenes)<=720:
            continue
        review = generate_json(prompt='Independently recalculate every example. Approve only accurate educational narration with a genuine reversal, matching evidence labels, and no personal advice. Return JSON with approved boolean and reason.\n'+json.dumps(episode), model=models['agents']['critic']['primary'],timeout_sec=100)
        if review.get('approved') is True:
            return episode
        prompt += '\nCorrect this issue: '+str(review.get('reason'))
    raise ValueError('No weekly episode passed review.')


@lru_cache(128)
def font(size, money):
    paths = ('C:/Windows/Fonts/consola.ttf','/usr/share/fonts/truetype/liberation2/LiberationMono-Regular.ttf') if money else ('C:/Windows/Fonts/georgiab.ttf','/usr/share/fonts/truetype/liberation2/LiberationSerif-Bold.ttf')
    candidates = [*paths, Path(paths[-1]).name,
                  'DejaVuSansMono.ttf' if money else 'DejaVuSerif-Bold.ttf']
    for candidate in candidates:
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def lettering(draw,xy,text,size,width,color,money=False):
    while size>20 and draw.textlength(text,font=font(size,money))>width:
        size-=2
    draw.text(xy,text,font=font(size,money),fill=color,anchor='lm')


def comparison_receipts(draw, scene, t, cues):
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
        draw.rounded_rectangle((x+6,230,x+550,641), radius=8, fill='#806e58')
        draw.rounded_rectangle((x,224,x+544,635), radius=8, fill='#fff8e9')
        lettering(draw,(x+32,282),title,45,480,'#173333')
        draw.line((x+32,329,x+511,329),fill='#c4b79f',width=3)
        for j,(label,value) in enumerate(rows):
            age = t - cues.get(label.lower(), 0) if scene in (4,5) and not (scene==5 and is_left) else 1.
            if label=='Both trips':
                age=t-cues['left_result' if is_left else 'right_result']
            if age <= 0:
                continue
            u = min(1., age/.30)
            y = 368 + j*56 + round(13*(1-u)**3)
            lettering(draw,(x+32,y),label,40,292,'#173333')
            draw.text((x+510,y),value,font=font(44,True),anchor='rm',fill='#173333')


def render(episode,cfg,models,work,output,pilot):
    beats=[dict(**s,scene=s['heading'],pose='explaining',camera_motion='steady') for s in episode['scenes']]
    shots=direct(cfg,models,beats,'landscape')
    clips=[]
    timings=[]
    for i,s in enumerate(shots):
        source=THEME/'shipping_pilot'/f'{i}.flac'
        marks=[]
        if not pilot or i in (2,4,5,8,10,11):
            source=work/f'{i}.mp3'
            marks=asyncio.run(_synth_tts(s['spoken_text'],cfg['audio']['tts_voice'],'-5%','+0Hz',source))
        raw=subprocess.check_output(['ffmpeg','-v','error','-i',str(source),'-ar','24000','-ac','1','-f','s16le','-'])
        pcm=array('h',raw)
        frames=math.ceil(len(pcm)/SAMPLES)+FPS
        pcm.extend([0]*(frames*SAMPLES-len(pcm)))
        clips.append(pcm)
        timings.append(marks)
    if not 180*24000 <= sum(map(len,clips)) <= 240*24000:
        seconds=sum(map(len,clips))/24000
        words=sum(len(s['spoken_text'].split()) for s in shots)
        raise PacingError(f'Last narration measured {seconds:.1f}s. Target about {round(words*207/seconds)} words, including closing.')
    wav=work/'voice.wav'
    with wave.open(str(wav),'wb') as audio:
        audio.setparams((1,2,24000,0,'NONE',''))
        for pcm in clips: audio.writeframes(pcm.tobytes())
    concat = work/'weekly-concat.txt'
    concat.write_text("file 'voice.wav'\n", encoding='utf8')
    cues = []
    cursor = 0.
    for index, clip in enumerate(clips):
        if index in (2,4,8):
            cues.append(dict(start=cursor, story_role='escalation' if index==2 else 'revelation'))
        cursor += len(clip)/24000
    mixed = work/'weekly.m4a'
    mix_soundtrack(concat,mixed,'44100',cues,cursor,cfg['audio'].get('sound_design'))
    output.parent.mkdir(parents=True,exist_ok=True)
    args=['ffmpeg','-v','error','-y','-f','rawvideo','-pix_fmt','rgb24','-s','1920x1080','-r',str(FPS),'-i','-','-i',str(mixed),'-c:v','libx264','-preset','veryfast','-crf','19','-pix_fmt','yuv420p','-c:a','copy','-movflags','+faststart',str(output)]
    clock=0
    with subprocess.Popen(args,stdin=subprocess.PIPE) as encoder:
        for i,(s,pcm) in enumerate(zip(shots,clips)):
            scene=i if pilot else (2,4,5,10)[i%4]
            if pilot and i==5:
                scene=4
            bg=set_art(scene,3)
            marks=timings[i]
            cues={name:cue_end(marks,phrase) for name,phrase in {
                'basket':'basket thirty dollars',
                'delivery':'delivery zero dollars' if i==5 else 'delivery six dollars',
                'soap':'soap fourteen dollars','total':'total forty four dollars' if i==5 else 'total thirty six dollars',
                'left_result':'fifty dollars' if i==8 else 'both paths land at forty four',
                'right_result':'nothing for soap' if i==8 else 'both paths land at forty four',
                'together':'look at them together'}.items()}
            start_bar=bar_cue(marks)
            d=ImageDraw.Draw(bg)
            ink='#fff2d8' if scene in (0,5,8,10) else '#173333'
            lettering(d,(76,140),s['heading'],108,1740,ink)
            d.rounded_rectangle((620,695,1820,929),radius=20,fill='#173638')
            revealed=bg.copy()
            lettering(ImageDraw.Draw(revealed),(677,812),s['evidence'],81,1090,'#fff2d8',True)
            for n in range(len(pcm)//SAMPLES):
                t=n/FPS
                reveal_at = cues['total'] if pilot and i in (4,5) else (0 if i==0 else 1.)
                if pilot and i in (8,10):
                    reveal_at=max(cues['left_result'],cues['right_result'])
                frame=(revealed if t>=reveal_at else bg).copy()
                if pilot and i in (4,5,8,10):
                    comparison_receipts(ImageDraw.Draw(frame),i,t,cues)
                progress_bar(frame,t,start_bar,(710,445,1360,490))
                chunk=pcm[n*SAMPLES:(n+1)*SAMPLES]
                amp=min(1,math.sqrt(sum(x*x for x in chunk)/SAMPLES)/2700)
                rig=render_finley_rig(shots[max(0,i-1)]['pose'],s['pose'],min(1,t/s.get('transition_sec',.5)),amp>.05,clock,fps=FPS,pose_elapsed=t,speech_energy=amp)
                progress=min(1,t/1.4)
                move=progress*progress*(3-2*progress)
                motion=s.get('camera_motion')
                scale=move if motion=='zoom_in' else 1-move if motion=='zoom_out' else 0
                height=round(790+46*scale)
                rig.thumbnail((540,height),Image.Resampling.LANCZOS)
                frame.paste(rig,(60,1010-rig.height),rig)
                encoder.stdin.write(frame.tobytes())
                clock+=1
        encoder.stdin.close()
        if encoder.wait(): raise RuntimeError('Video encode failed')
    subprocess.run(['ffmpeg','-v','error','-xerror','-i',str(output),'-f','null','-'],check=True)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--publish',action='store_true')
    args=parser.parse_args()
    cfg=yaml.safe_load((THEME/'theme.yaml').read_text(encoding='utf8'))
    models=yaml.safe_load(Path('config/models.yaml').read_text())
    history=json.loads(HISTORY.read_text(encoding='utf8')) if HISTORY.exists() else []
    week=datetime.now(timezone.utc).strftime('%G-W%V')
    day=datetime.now(timezone.utc).weekday()
    slot='midweek' if day < 5 else 'weekend'
    if args.publish and any(r['week']==week and r.get('slot','weekend')==slot for r in history): return
    with TemporaryDirectory() as td:
        work=Path(td)
        output=(work if args.publish else Path('tmp'))/'weekly-episode.mp4'
        feedback=''
        for attempt in range(3):
            episode=draft(history,cfg,models,feedback)
            closing=closing_line(cfg['outro'],' '.join(s['spoken_text'] for s in episode['scenes']))
            episode['scenes'][-1]['spoken_text'] += ' ' + closing
            try:
                render(episode,cfg,models,work,output,not history)
                break
            except PacingError as exc:
                if not history or attempt==2:
                    raise
                feedback='\nMeasured pacing correction: '+str(exc)
        if args.publish:
            cfg['publishing']['description_hashtags']=[t for t in cfg['publishing']['description_hashtags'] if t.casefold()!='#shorts']
            record=upload_video(output,episode,cfg)
            history.append(dict(**record,week=week,slot=slot))
            HISTORY.write_text(json.dumps(history,indent=2)+'\n',encoding='utf8')


if __name__=='__main__':
    main()
