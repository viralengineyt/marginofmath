from argparse import ArgumentParser
from pathlib import Path

from engine.renderer.finley_rig import POSE_PARAMS, render_finley_rig


def main() -> None:
    parser = ArgumentParser(description='Export stills of the live Finley rig.')
    parser.add_argument('--output', type=Path, default=Path('tmp/finley-sprites'))
    out_dir = parser.parse_args().output
    out_dir.mkdir(parents=True, exist_ok=True)
    for pose in POSE_PARAMS:
        sprite = render_finley_rig(pose, pose, 1.0, False, 0)
        sprite.save(out_dir / f'{pose}.png')
    print(f'Exported {len(POSE_PARAMS)} Finley pose stills to {out_dir}')


if __name__ == '__main__':
    main()
