// Game-style score cards: each person's money left, a segmented meter, and the last thing they paid for.
import React from 'react';
import { interpolate, useCurrentFrame, useVideoConfig } from 'remotion';
import { ramp } from '../anim';
import { DigitRoll } from '../components/DigitRoll';
import { C, EASE, FONT } from '../theme';
import type { TwoPaths } from '../types';
import { ACCENT, GAIN, LOSS, money, type Event } from './world';

const INK = '#1C1B19';
const SEGMENTS = 10;

const Card: React.FC<{ tp: TwoPaths; path: number; evs: Event[]; left: number; enter: number; dim: number }> = ({ tp, path, evs, left, enter, dim }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const t = frame / fps;
  const mine = evs.filter((e) => e.path === path);
  const done = mine.filter((e) => t >= e.at);
  const last = done[done.length - 1];
  const lastFrame = last ? Math.round(last.at * fps) : 0;
  const settle = last ? ramp(frame, lastFrame, 22, EASE.out) : 1;
  const value = last ? interpolate(settle, [0, 1], [last.before, last.after]) : tp.budget;
  const shown = last ? last.after : tp.budget;
  const frac = Math.max(0, Math.min(1.2, value / tp.budget));
  const hitAge = last ? frame - lastFrame : 999;
  const shake = last && last.amount < 0 && hitAge < 18 ? Math.sin(hitAge * 1.9) * (18 - hitAge) * 0.7 : 0;
  const flash = last && hitAge < 14 ? 1 - hitAge / 14 : 0;
  const low = frac < 0.3;
  const p = tp.paths[path];
  const accent = ACCENT[path];
  return (
    <div
      style={{
        position: 'absolute',
        left,
        top: 250 - (1 - enter) * 360,
        opacity: 1 - 0.45 * dim,
        width: 470,
        height: 300,
        translate: `${shake}px 0px`,
        background: '#FFFFFF',
        border: `7px solid ${flash > 0 && last ? (last.amount < 0 ? LOSS : GAIN) : INK}`,
        borderRadius: 30,
        boxShadow: `0 12px 0 ${accent}`,
        padding: '20px 26px',
        boxSizing: 'border-box',
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
        <div
          style={{
            fontFamily: FONT.sans,
            fontWeight: 700,
            fontSize: 26,
            color: '#fff',
            background: accent,
            borderRadius: 12,
            padding: '2px 12px',
          }}
        >
          {`P${path + 1}`}
        </div>
        <div style={{ fontFamily: FONT.sans, fontWeight: 700, fontSize: 46, color: C.ink, lineHeight: 1 }}>{p.name}</div>
      </div>
      <div
        style={{
          fontFamily: FONT.hand,
          fontSize: 32,
          color: C.inkSoft,
          marginTop: 6,
          whiteSpace: 'nowrap',
          overflow: 'hidden',
          textOverflow: 'ellipsis',
        }}
      >
        {p.choice}
      </div>
      <div style={{ marginTop: 4, height: 92 }}>
        <DigitRoll
          key={last ? `${last.path}-${last.index}` : 'start'}
          value={money(shown, tp.currency)}
          from={last ? lastFrame : 0}
          fontSize={80}
          color={low ? LOSS : C.ink}
          fontFamily={FONT.sans}
          len={22}
        />
      </div>
      <div style={{ display: 'flex', gap: 6, marginTop: 8 }}>
        {Array.from({ length: SEGMENTS }).map((_, i) => {
          const fill = Math.max(0, Math.min(1, frac * SEGMENTS - i));
          return (
            <div key={i} style={{ flex: 1, height: 28, borderRadius: 7, border: `4px solid ${INK}`, background: '#F1EEE6', overflow: 'hidden' }}>
              <div style={{ width: `${fill * 100}%`, height: '100%', background: low ? LOSS : accent }} />
            </div>
          );
        })}
      </div>
    </div>
  );
};

export const Hud: React.FC<{ tp: TwoPaths; evs: Event[]; from: number; pickFrom: number }> = ({ tp, evs, from, pickFrom }) => {
  const frame = useCurrentFrame();
  const enter = ramp(frame, from, 18, EASE.snap);
  const pick = ramp(frame, pickFrom, 18, EASE.out);
  return (
    <>
      <Card tp={tp} path={0} evs={evs} left={45} enter={enter} dim={tp.pick === 0 ? 0 : pick} />
      <Card tp={tp} path={1} evs={evs} left={565} enter={enter} dim={tp.pick === 1 ? 0 : pick} />
    </>
  );
};
