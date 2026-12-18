import React from 'react';
import { AbsoluteFill, interpolate, useCurrentFrame, useVideoConfig } from 'remotion';
import { ramp } from '../anim';
import { EASE } from '../theme';
import type { ShortProps } from '../types';

// "Retention edit": a short-form editor's punch-ins. The picture changes framing every ~2 seconds,
// on the start of a caption line, so a 35-50s Short never sits on one static frame for long.
// Each new beat opens wide so its scene is seen whole; lines inside a beat alternate between a
// tight punch-in and a medium frame. Captions and the Margin Rule stay outside the camera.

export type Shot = { s: number; ox: number; oy: number };
export type Cut = { t: number; shot: Shot };

const WIDE: Shot = { s: 1, ox: 50, oy: 50 };
const MEDIUM: Shot = { s: 1.025, ox: 50, oy: 46 };
// Kept at or under 7% so text near the 60px side margins is cropped by 40px at most.
const TIGHT: Shot[] = [
  { s: 1.06, ox: 50, oy: 40 },
  { s: 1.05, ox: 45, oy: 56 },
  { s: 1.07, ox: 55, oy: 42 },
  { s: 1.055, ox: 50, oy: 62 },
];

const MIN_GAP = 1.8; // seconds between framing changes
const MAX_GAP = 3.2; // longer holds get an extra cut in the middle

export const shotPlan = (props: Pick<ShortProps, 'beats' | 'captions' | 'outro'>): Cut[] => {
  const { beats, captions, outro } = props;
  const hook = beats.find((b) => b.role === 'hook');
  const hookEnd = hook ? hook.end : 0;
  const outroStart = outro.start;
  // new beats always open wide
  const anchors = beats
    .filter((b) => b.role !== 'hook' && b.start >= hookEnd - 0.05 && b.start < outroStart - 0.5)
    .map((b) => b.start);
  const times: { t: number; anchor: boolean }[] = anchors.map((t) => ({ t, anchor: true }));
  const far = (t: number) => times.every((x) => Math.abs(x.t - t) >= MIN_GAP);
  for (const c of captions) {
    if (c.isMarginRule) continue;
    if (c.start < hookEnd + 0.3 || c.start > outroStart - 1.2) continue;
    if (far(c.start)) times.push({ t: c.start, anchor: false });
  }
  times.sort((a, b) => a.t - b.t);
  // fill long holds (pauses, slow lines) with a cut in the middle
  const filled: { t: number; anchor: boolean }[] = [];
  const edges = [...times, { t: outroStart, anchor: true }];
  let prev = hookEnd;
  for (const e of edges) {
    const gap = e.t - prev;
    if (gap > MAX_GAP && prev >= hookEnd) {
      const n = Math.floor(gap / ((MIN_GAP + MAX_GAP) / 2));
      for (let i = 1; i <= n; i++) {
        const t = prev + (gap * i) / (n + 1);
        if (t - prev >= MIN_GAP * 0.9 && e.t - t >= MIN_GAP * 0.9) filled.push({ t, anchor: false });
      }
    }
    if (e.t < outroStart) filled.push(e);
    prev = e.t;
  }
  filled.sort((a, b) => a.t - b.t);
  const cuts: Cut[] = [];
  let k = 0;
  let tight = 0;
  for (const x of filled) {
    if (x.anchor) {
      k = 0;
      cuts.push({ t: x.t, shot: WIDE });
      continue;
    }
    const shot = k % 2 === 0 ? TIGHT[tight++ % TIGHT.length] : MEDIUM;
    k++;
    cuts.push({ t: x.t, shot });
  }
  // the Margin Rule and the loop back to frame 0 are always wide
  cuts.push({ t: outroStart, shot: WIDE });
  return cuts;
};

export const Camera: React.FC<{ cuts: Cut[]; enabled: boolean; children: React.ReactNode }> = ({ cuts, enabled, children }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  if (!enabled || cuts.length === 0) return <>{children}</>;
  const t = frame / fps;
  let i = -1;
  for (let j = 0; j < cuts.length; j++) if (cuts[j].t <= t) i = j;
  const cur = i >= 0 ? cuts[i].shot : WIDE;
  const before = i >= 1 ? cuts[i - 1].shot : WIDE;
  const at = i >= 0 ? Math.round(cuts[i].t * fps) : 0;
  const next = i + 1 < cuts.length ? Math.round(cuts[i + 1].t * fps) : at + 4 * fps;
  // a fast punch (0.1s) into the new framing, then a slow drift so the hold is never frozen
  const p = i >= 0 ? ramp(frame, at, Math.max(3, Math.round(0.1 * fps)), EASE.snap) : 1;
  const drift = cur.s > 1 ? 1 + 0.008 * ramp(frame, at, Math.max(1, next - at), EASE.inOut) : 1;
  const s = interpolate(p, [0, 1], [before.s, cur.s]) * drift;
  const ox = interpolate(p, [0, 1], [before.ox, cur.ox]);
  const oy = interpolate(p, [0, 1], [before.oy, cur.oy]);
  return <AbsoluteFill style={{ scale: String(s), transformOrigin: `${ox}% ${oy}%` }}>{children}</AbsoluteFill>;
};
