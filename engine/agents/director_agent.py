"""Choose renderable shot directions for an approved sequence."""
import json
from pathlib import Path

from engine.agents.strategy_store import format_learned_rules_prompt
from engine.llm_client import generate_json
from engine.renderer.shot_recipes import resolve_shot_recipe, select_visual_recipe, synthesize_curves_from_chart


def _apply_visual_recipe(beats: list[dict], visual_recipe: str) -> list[dict]:
    enriched: list[dict] = []
    for beat in beats:
        item = dict(beat, visual_recipe=beat.get('visual_recipe') or visual_recipe)
        chart = item.get('chart')
        if (
            visual_recipe == 'animated_curve'
            and isinstance(chart, dict)
            and not chart.get('curve_a')
            and not chart.get('receipt')
            and chart.get('rows')
        ):
            curve_a, curve_b = synthesize_curves_from_chart(chart)
            item['chart'] = dict(chart, curve_a=curve_a, curve_b=curve_b)
        enriched.append(item)
    return enriched


def direct(theme, models, beats, format_name, *, visual_recipe: str | None = None):
    settings = theme.get('director')
    chosen_recipe = select_visual_recipe(beats, requested_recipe=visual_recipe) if format_name == 'short' else (visual_recipe or 'comparison_cards')
    if not settings:
        return _apply_visual_recipe(beats, chosen_recipe)
    requests = []
    for index, beat in enumerate(beats):
        role = beat.get('story_role')
        poses = settings['poses']
        if role == 'hook':
            poses = theme['script']['hook_poses']
        elif role == 'pause' or beat.get('chart'):
            poses = [beat['pose']]
        if role in ('pause', 'hook'):
            cameras = ['steady']
        elif beat.get('chart'):
            cameras = ['punch_in', 'steady']
        else:
            cameras = ['steady', 'zoom_in', 'zoom_out', 'punch_in']
        requests.append(dict(index=index, text=beat['spoken_text'], role=role, scene=beat.get('scene'),
                             pose_options=poses, camera_options=cameras))
    model = models['agents']['director']
    brief = Path(settings['prompt_path']).read_text(encoding='utf8')
    learned = format_learned_rules_prompt(max_rules=8)
    if learned:
        brief = brief + '\nLearned Edit & Video QA Rules:\n' + learned
    try:
        plan = generate_json(prompt=brief + '\n' + format_name + '\n' + json.dumps(requests),
                             model=model['primary'], thinking_level=model['thinking_level'],
                             timeout_sec=model['timeout_sec'], fallback_model=model['fallback'],
                             fallback_thinking_level=model.get('fallback_thinking_level'))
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
        return _apply_visual_recipe(directed, chosen_recipe)
    except (RuntimeError, ValueError) as exc:
        print(f'Director unavailable ({exc}); using approved staging.', flush=True)
        return _apply_visual_recipe([dict(b, shot_recipe=resolve_shot_recipe(b)) for b in beats], chosen_recipe)
