import React from 'react';
import { interpolate, useCurrentFrame } from 'remotion';
import { ramp } from '../anim';
import { C, EASE, FONT } from '../theme';
import type { Chart } from '../types';
import { DigitRoll } from './DigitRoll';
import { MarkerCircle } from './Ink';
import { PixelBurst } from './PixelBurst';

const split = (v: string) => {
  // "$2.50" -> prefix "$", number "2.50", suffix ""
  const m = v.match(/^([^0-9-]*)(-?[0-9][0-9,]*(?:\.[0-9]+)?)(.*)$/);
  return m ? { pre: m[1], num: m[2], post: m[3] } : { pre: '', num: '', post: v };
};

/**
 * Two or more rows compared as hand-drawn bars. The most expensive row is the one we circle in red;
 * the cheapest gets the coin burst. Each row lands on its own cue frame.
 */
export const VersusBars: React.FC<{ chart: Chart; cues: number[]; circleAt: number; width: number }> = ({
  chart,
  cues,
  circleAt,
  width,
}) => {
  const frame = useCurrentFrame();
  const nums = chart.rows.map((r) => r.num ?? 0);
  const max = Math.max(...nums, 1e-9);
  const hasNums = chart.rows.every((r) => r.num !== null);
  const hi = hasNums ? nums.indexOf(Math.max(...nums)) : -1;
  const lo = hasNums && chart.rows.length > 1 ? nums.indexOf(Math.min(...nums)) : -1;
  const barMax = width - 40;
  return (
    <div style={{ position: 'relative', width, display: 'flex', flexDirection: 'column', gap: 34 }}>
      {chart.rows.map((row, i) => {
        const at = cues[i] ?? cues[cues.length - 1];
        const p = ramp(frame, at, 24, EASE.out);
        const grow = ramp(frame, at + 4, 30, EASE.out);
        const color = i === hi ? C.red : C.blue;
        const v = split(row.value);
        const barW = Math.max(80, (hasNums ? nums[i] / max : 1) * barMax);
        return (
          <div key={i} style={{ position: 'relative', opacity: p, translate: `${(1 - p) * 60}px 0px` }}>
            <div style={{ fontFamily: FONT.sans, fontWeight: 600, fontSize: 46, color: C.ink, marginBottom: 8 }}>
              {row.label}
            </div>
            <div style={{ position: 'relative', height: 104, display: 'flex', alignItems: 'center' }}>
              <div
                style={{
                  position: 'absolute',
                  left: 0,
                  top: 6,
                  height: 92,
                  width: barW * grow,
                  background: color,
                  opacity: 0.14,
                  borderRadius: 14,
                }}
              />
              <div
                style={{
                  position: 'absolute',
                  left: 0,
                  top: 6,
                  height: 92,
                  width: barW * grow,
                  border: `6px solid ${color}`,
                  borderRadius: 14,
                  boxSizing: 'border-box',
                }}
              />
              <div style={{ position: 'relative', paddingLeft: 26, color }}>
                {v.num ? (
                  <>
                    <span style={{ fontFamily: FONT.sans, fontWeight: 700, fontSize: 76 }}>{v.pre}</span>
                    <DigitRoll value={v.num} from={at + 2} fontSize={76} color={color} fontFamily={FONT.sans} />
                    <span style={{ fontFamily: FONT.sans, fontWeight: 700, fontSize: 52 }}>{v.post}</span>
                  </>
                ) : (
                  <span style={{ fontFamily: FONT.sans, fontWeight: 700, fontSize: 64 }}>{row.value}</span>
                )}
              </div>
              {i === hi ? (
                <div style={{ position: 'absolute', left: 4, top: -20 }}>
                  <MarkerCircle w={Math.min(barW + 30, width - 10)} h={140} from={circleAt} seed={`row${i}`} />
                </div>
              ) : null}
              {i === lo ? <PixelBurst fx="collectBurst" from={at + 14} x={barW * 0.82} y={52} pixel={5} seed={3} /> : null}
            </div>
          </div>
        );
      })}
    </div>
  );
};

/** Two growth curves drawn on, for compounding stories. */
export const Curves: React.FC<{ chart: Chart; from: number; width: number; height: number }> = ({
  chart,
  from,
  width,
  height,
}) => {
  const frame = useCurrentFrame();
  const a = chart.curveA ?? [];
  const b = chart.curveB ?? [];
  const all = [...a, ...b];
  const max = Math.max(...all, 1e-9);
  const min = Math.min(...all, 0);
  const path = (s: number[]) =>
    s
      .map((v, i) => {
        const x = (i / Math.max(1, s.length - 1)) * (width - 20) + 10;
        const y = height - 10 - ((v - min) / (max - min || 1)) * (height - 30);
        return `${i ? 'L' : 'M'}${x.toFixed(1)},${y.toFixed(1)}`;
      })
      .join('');
  const p = ramp(frame, from, 70, EASE.inOut);
  return (
    <svg width={width} height={height} style={{ overflow: 'visible' }}>
      <line x1={10} y1={height - 10} x2={width - 10} y2={height - 10} stroke={C.ink} strokeWidth={5} strokeLinecap="round" />
      <line x1={10} y1={10} x2={10} y2={height - 10} stroke={C.ink} strokeWidth={5} strokeLinecap="round" />
      {[a, b].map((s, k) => (
        <path
          key={k}
          d={path(s)}
          fill="none"
          stroke={k === 0 ? C.red : C.blue}
          strokeWidth={10}
          strokeLinecap="round"
          strokeLinejoin="round"
          pathLength={1}
          strokeDasharray={1}
          strokeDashoffset={1 - interpolate(p, [k * 0.15, 0.85 + k * 0.15], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' })}
        />
      ))}
    </svg>
  );
};

/** A ring split into slices, drawn on clockwise. */
export const Donut: React.FC<{ chart: Chart; from: number; size: number }> = ({ chart, from, size }) => {
  const frame = useCurrentFrame();
  const slices = chart.slices ?? [];
  const total = slices.reduce((s, x) => s + Math.max(0.01, x.value), 0) || 1;
  const r = size / 2 - 30;
  const circ = 2 * Math.PI * r;
  let acc = 0;
  const p = ramp(frame, from, 50, EASE.inOut);
  return (
    <svg width={size} height={size} style={{ rotate: '-90deg' }}>
      {slices.map((s, i) => {
        const frac = Math.max(0.01, s.value) / total;
        const start = acc;
        acc += frac;
        const shown = Math.max(0, Math.min(frac, p - start));
        return (
          <circle
            key={i}
            cx={size / 2}
            cy={size / 2}
            r={r}
            fill="none"
            stroke={s.highlight || i === 0 ? C.red : i % 2 ? C.blue : C.inkSoft}
            strokeWidth={54}
            strokeDasharray={`${shown * circ} ${circ}`}
            strokeDashoffset={-start * circ}
          />
        );
      })}
    </svg>
  );
};
