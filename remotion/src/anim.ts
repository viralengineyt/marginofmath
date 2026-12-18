import { interpolate, type EasingFunction } from 'remotion';
import { EASE } from './theme';

/** 0..1 progress of a ramp that starts at frame `from` and lasts `len` frames. */
export const ramp = (frame: number, from: number, len: number, easing: EasingFunction = EASE.out) =>
  interpolate(frame, [from, from + Math.max(1, len)], [0, 1], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
    easing,
  });

/** Fade in over `inLen`, hold, fade out over `outLen` before `to`. */
export const window01 = (frame: number, from: number, to: number, inLen = 12, outLen = 10) =>
  Math.min(ramp(frame, from, inLen), 1 - ramp(frame, to - outLen, outLen, EASE.in));

export const sec = (s: number, fps: number) => Math.round(s * fps);

/** Small deterministic PRNG (mulberry32) so every render of a frame looks the same. */
export const rng = (seed: number) => {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
};

export const hashStr = (s: string) => {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619);
  return h >>> 0;
};
