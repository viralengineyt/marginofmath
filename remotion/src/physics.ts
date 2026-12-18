// Coins that fall and pile up, simulated with Rapier, the physics engine that React Three Rapier wraps.
// React Three Rapier steps the world in real time, which does not work when Remotion renders frames out of
// order across several browser tabs. So the same engine runs once, before rendering, in its cross-platform
// deterministic build, and every frame just reads the stored positions.
import RAPIER from '@dimforge/rapier2d-deterministic-compat';
import type { CoinTrack } from './types';
import { rng } from './anim';

// world units are metres; 1 m = SCALE px on screen
export const SCALE = 60;
export const COIN_R = 26 / SCALE;

export type PileSpec = { count: number; width: number; height: number; seed: number };

export async function simulatePiles(piles: PileSpec[], fps: number, seconds: number): Promise<CoinTrack[][]> {
  await RAPIER.init();
  const out: CoinTrack[][] = [];
  for (const pile of piles) {
    const world = new RAPIER.World({ x: 0, y: 9.81 * 2.2 });
    const w = pile.width / SCALE;
    const h = pile.height / SCALE;
    // a box open at the top: floor and two walls (y grows downwards, like the screen)
    const fixed = (x: number, y: number, hw: number, hh: number) => {
      const body = world.createRigidBody(RAPIER.RigidBodyDesc.fixed().setTranslation(x, y));
      world.createCollider(RAPIER.ColliderDesc.cuboid(hw, hh).setFriction(0.9).setRestitution(0.15), body);
    };
    fixed(w / 2, h + 0.25, w / 2 + 0.5, 0.25);
    fixed(-0.25, h / 2, 0.25, h);
    fixed(w + 0.25, h / 2, 0.25, h);
    const r = rng(pile.seed);
    const coins = Array.from({ length: pile.count }, (_, i) => {
      const x = COIN_R + 0.15 + r() * (w - 2 * COIN_R - 0.3);
      const y = -1.2 - i * 0.55 - r() * 0.3;
      const body = world.createRigidBody(
        RAPIER.RigidBodyDesc.dynamic()
          .setTranslation(x, y)
          .setRotation((r() - 0.5) * 2)
          .setLinvel((r() - 0.5) * 1.2, 0)
          .setAngvel((r() - 0.5) * 8)
          .setCcdEnabled(true),
      );
      world.createCollider(
        RAPIER.ColliderDesc.ball(COIN_R).setFriction(0.8).setRestitution(0.28).setDensity(2.0),
        body,
      );
      return body;
    });
    const sub = 4;
    world.timestep = 1 / (fps * sub);
    const frames = Math.ceil(seconds * fps);
    const tracks: CoinTrack[] = coins.map(() => ({ x: [], y: [], a: [] }));
    for (let f = 0; f < frames; f++) {
      for (let s = 0; s < sub; s++) world.step();
      coins.forEach((b, i) => {
        const p = b.translation();
        tracks[i].x.push(Math.round(p.x * SCALE * 10) / 10);
        tracks[i].y.push(Math.round(p.y * SCALE * 10) / 10);
        tracks[i].a.push(Math.round(b.rotation() * 1000) / 1000);
      });
    }
    world.free();
    out.push(tracks);
  }
  return out;
}
