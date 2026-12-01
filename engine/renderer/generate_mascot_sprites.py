from pathlib import Path
from engine.renderer.finley_rig import POSE_PARAMS, render_finley_rig

OUT_DIR = Path('config/themes/money_psychology/assets/mascot')


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for pose_name in POSE_PARAMS:
        sprite = render_finley_rig(pose_a=pose_name, is_speaking=False, frame_idx=0)
        sprite.save(OUT_DIR / f'{pose_name}.png')
    print(f'Generated {len(POSE_PARAMS)} reference-matched Finley sprites in {OUT_DIR}')


if __name__ == '__main__':
    main()
