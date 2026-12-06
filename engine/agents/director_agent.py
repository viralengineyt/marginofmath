"""Choose renderable shot directions for an approved sequence."""
import json
from pathlib import Path

from engine.llm_client import generate_json
from engine.renderer.shot_recipes import resolve_shot_recipe


def direct(theme, models, beats, format_name):
    settings = theme.get('director')
    if not settings:
        return beats
    requests = []
    for index, beat in enumerate(beats):
        role = beat.get('story_role')
        poses = settings['poses']
        if role == 'hook':
            poses = theme['script']['hook_poses']
        elif role == 'pause' or beat.get('chart'):
            poses = [beat['pose']]
        cameras = ['steady'] if role in ('pause', 'hook') or beat.get('chart') else ['steady', 'zoom_in', 'zoom_out']
        requests.append(dict(index=index, text=beat['spoken_text'], role=role, scene=beat.get('scene'),
                             pose_options=poses, camera_options=cameras))
    model = models['agents']['director']
    brief = Path(settings['prompt_path']).read_text(encoding='utf8')
    try:
        plan = generate_json(prompt=brief + '\n' + format_name + '\n' + json.dumps(requests),
                             model=model['primary'], thinking_level=model['thinking_level'],
                             timeout_sec=model['timeout_sec'], fallback_model=model['fallback'])
        shots = plan.get('shots') if isinstance(plan, dict) else None
        if not isinstance(shots, list) or len(shots) != len(beats):
            raise ValueError('incorrect shot count')
        directed = []
        for spec, beat, shot in zip(requests, beats, shots):
            if (not isinstance(shot, dict) or shot.get('index') != spec['index']
                    or shot.get('pose') not in spec['pose_options']
                    or shot.get('camera') not in spec['camera_options']
                    or shot.get('transition') not in ('quick', 'settled')):
                raise ValueError(f"invalid shot {spec['index']}")
            directed.append(dict(beat, pose=shot['pose'], camera_motion=shot['camera'],
                                 shot_recipe=resolve_shot_recipe(beat, shot.get('recipe')),
                                 transition_sec=.24 if shot['transition']=='quick' else .52))
        print(f'Gemini directed {len(beats)} {format_name} shots.', flush=True)
        return directed
    except (RuntimeError, ValueError) as exc:
        print(f'Director unavailable ({exc}); using approved staging.', flush=True)
        return [dict(b, shot_recipe=resolve_shot_recipe(b)) for b in beats]
