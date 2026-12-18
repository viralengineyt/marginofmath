// The 2.5D world of the two-paths Short: a simple pinhole camera over two straight lanes.
// World units are metres: x across (left negative), y up from the road, z forward from the camera.
import type { Beat, TwoPaths } from '../types';

export const CAM = { height: 1.6, focal: 900, cx: 540, horizon: 700 };

/** Screen position of a world point. */
export const project = (x: number, y: number, z: number) => ({
  sx: CAM.cx + (CAM.focal * x) / z,
  sy: CAM.horizon + (CAM.focal * (CAM.height - y)) / z,
  k: CAM.focal / z, // pixels per world unit at that depth
});

export const LANE = { center: 0.94, half: 0.55 };
export const laneX = (i: number) => (i === 0 ? -LANE.center : LANE.center);

// where the two walkers stay on screen, and where a price card is collected
export const WALKER_Z = 3.4;
export const HIT_Z = 3.75;
export const FAR_Z = 30;
export const RUN_SPEED = 5; // metres a second while the story plays out
export const PAYOFF_SPEED = 2.5;

export type Phases = {
  hook?: Beat;
  escalation?: Beat;
  pause?: Beat;
  revelation?: Beat;
  payoff?: Beat;
  outroStart: number;
};

export const phases = (beats: Beat[], outroStart: number): Phases => ({
  hook: beats.find((b) => b.role === 'hook'),
  escalation: beats.find((b) => b.role === 'escalation'),
  pause: beats.find((b) => b.role === 'pause'),
  revelation: beats.find((b) => b.role === 'revelation'),
  payoff: beats.find((b) => b.role === 'payoff'),
  outroStart,
});

const smooth = (t: number, a: number, len: number) => {
  const u = Math.max(0, Math.min(1, (t - a) / len));
  return u * u * (3 - 2 * u);
};

/** How fast the world scrolls at time t (seconds). */
export const speedAt = (t: number, ph: Phases) => {
  const go = ph.escalation?.start ?? 0;
  const stop = ph.pause?.start ?? ph.revelation?.start ?? ph.outroStart;
  const resume = ph.payoff?.start ?? ph.outroStart;
  const run = RUN_SPEED * smooth(t, go, 0.4) * (1 - smooth(t, stop - 0.1, 0.35));
  const after = PAYOFF_SPEED * smooth(t, resume, 0.5) * (1 - smooth(t, ph.outroStart - 0.3, 0.3));
  return t < resume ? run : after;
};

/** Distance travelled at every frame (index = frame). */
export const distanceTable = (frames: number, fps: number, ph: Phases) => {
  const out = new Float64Array(frames + 1);
  for (let i = 1; i <= frames; i++) out[i] = out[i - 1] + speedAt((i - 0.5) / fps, ph) / fps;
  return out;
};

export type Event = { path: number; index: number; label: string; amount: number; at: number; before: number; after: number };

/** Every step of both paths in time order, with the running total before and after it. */
export const events = (tp: TwoPaths): Event[] => {
  const out: Event[] = [];
  tp.paths.forEach((p, path) => {
    let total = tp.budget;
    p.steps.forEach((s, index) => {
      out.push({ path, index, label: s.label, amount: s.amount, at: s.at, before: total, after: total + s.amount });
      total += s.amount;
    });
  });
  return out.sort((a, b) => a.at - b.at);
};

/** What a path's total reads at time t. */
export const totalAt = (tp: TwoPaths, path: number, t: number) => {
  let total = tp.budget;
  for (const s of tp.paths[path].steps) if (t >= s.at) total += s.amount;
  return total;
};

export const money = (value: number, currency: string, signed = false) => {
  const v = Math.round(Math.abs(value) * 100) / 100;
  const whole = Number.isInteger(v) ? v.toLocaleString('en-US') : v.toLocaleString('en-US', { minimumFractionDigits: 2 });
  const sign = value < 0 ? '−' : signed ? '+' : '';
  return `${sign}${currency}${whole}`;
};

export const ACCENT = ['#E07A3F', '#5B5BD6'];
export const LOSS = '#E23B2E';
export const GAIN = '#1F9D57';
