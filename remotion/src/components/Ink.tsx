import React from 'react';
import { AbsoluteFill, interpolate, useCurrentFrame } from 'remotion';
import { ramp, rng, hashStr } from '../anim';
import { C, EASE, FONT } from '../theme';

/** Warm paper with a faint maths-notebook grid and a very slow push-in. */
export const Paper: React.FC<{ children: React.ReactNode; push?: number; durationInFrames: number }> = ({
  children,
  push = 0.02,
  durationInFrames,
}) => {
  const frame = useCurrentFrame();
  const scale = 1 + push * ramp(frame, 0, durationInFrames, EASE.inOut);
  return (
    <AbsoluteFill style={{ backgroundColor: C.paper }}>
      <AbsoluteFill
        style={{
          backgroundImage: `linear-gradient(${C.grid} 2px, transparent 2px), linear-gradient(90deg, ${C.grid} 2px, transparent 2px)`,
          backgroundSize: '60px 60px',
          backgroundPosition: '-1px -1px',
          opacity: 0.55,
        }}
      />
      <AbsoluteFill style={{ scale: String(scale) }}>{children}</AbsoluteFill>
    </AbsoluteFill>
  );
};

/** Text that writes itself on at about `cps` characters a second, like a marker on paper. */
export const Handwrite: React.FC<{
  text: string;
  from: number;
  cps?: number;
  fps: number;
  style?: React.CSSProperties;
  maxDurationFrames?: number;
}> = ({ text, from, cps = 14, fps, style, maxDurationFrames }) => {
  const frame = useCurrentFrame();
  let len = (text.length / cps) * fps;
  if (maxDurationFrames) len = Math.min(len, maxDurationFrames);
  const shown = interpolate(frame, [from, from + Math.max(1, len)], [0, text.length], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const whole = Math.floor(shown);
  const partial = shown - whole;
  return (
    <span style={{ fontFamily: FONT.hand, fontWeight: 700, color: C.ink, ...style }}>
      <span>{text.slice(0, whole)}</span>
      {whole < text.length ? (
        <span style={{ opacity: partial }}>{text[whole]}</span>
      ) : null}
      <span style={{ opacity: 0 }}>{text.slice(whole + 1)}</span>
    </span>
  );
};

const markerPath = (len: number, seed: number, thick: number) => {
  const r = rng(seed);
  const n = 32;
  const top: string[] = [];
  const bot: string[] = [];
  for (let i = 0; i <= n; i++) {
    const t = i / n;
    const x = t * len;
    const mid = thick + Math.sin(t * Math.PI * 1.4 + 0.3) * thick * 0.18 - t * thick * 0.35 + (r() - 0.5) * 1.6;
    const w = Math.max(2, thick * (0.75 + Math.sin(t * Math.PI) * 0.35) - Math.max(0, t - 0.9) * thick * 4 + (r() - 0.5) * 2);
    top.push(`${x.toFixed(1)},${(mid - w / 2).toFixed(1)}`);
    bot.push(`${x.toFixed(1)},${(mid + w / 2).toFixed(1)}`);
  }
  return `M${top.join('L')}L${bot.reverse().join('L')}Z`;
};

/** A marker stroke drawn left to right under a word or a heading. */
export const MarkerUnderline: React.FC<{
  width: number;
  from: number;
  len?: number;
  color?: string;
  thick?: number;
  seed?: string;
  style?: React.CSSProperties;
}> = ({ width, from, len = 12, color = C.red, thick = 16, seed = 'u', style }) => {
  const frame = useCurrentFrame();
  const p = ramp(frame, from, len, EASE.out);
  const h = thick * 2.4;
  return (
    <svg width={width} height={h} style={{ overflow: 'visible', ...style }}>
      <defs>
        <clipPath id={`clip-${seed}`}>
          <rect x={0} y={-20} width={width * p} height={h + 40} />
        </clipPath>
      </defs>
      <path d={markerPath(width, hashStr(seed), thick)} fill={color} opacity={0.9} clipPath={`url(#clip-${seed})`} />
    </svg>
  );
};

/** A hand-drawn ellipse that circles something in red. */
export const MarkerCircle: React.FC<{ w: number; h: number; from: number; len?: number; color?: string; seed?: string }> = ({
  w,
  h,
  from,
  len = 16,
  color = C.red,
  seed = 'c',
}) => {
  const frame = useCurrentFrame();
  const p = ramp(frame, from, len, EASE.out);
  const r = rng(hashStr(seed));
  const pts: string[] = [];
  const turns = 1.12;
  const n = 60;
  for (let i = 0; i <= n; i++) {
    const t = (i / n) * turns * Math.PI * 2 - 2.2;
    const wob = 1 + (r() - 0.5) * 0.04;
    pts.push(`${(w / 2 + Math.cos(t) * (w / 2) * wob).toFixed(1)},${(h / 2 + Math.sin(t) * (h / 2) * wob).toFixed(1)}`);
  }
  const d = `M${pts.join('L')}`;
  const total = Math.PI * (w + h) * 0.55 * turns;
  return (
    <svg width={w} height={h} style={{ position: 'absolute', overflow: 'visible', pointerEvents: 'none' }}>
      <path
        d={d}
        fill="none"
        stroke={color}
        strokeWidth={9}
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeDasharray={total}
        strokeDashoffset={total * (1 - p)}
      />
    </svg>
  );
};

/** A sticker that slams in once (scale overshoot), then sits still. */
export const Sticker: React.FC<{
  text: string;
  from: number;
  color?: string;
  bg?: string;
  rotate?: number;
  size?: number;
  style?: React.CSSProperties;
}> = ({ text, from, color = '#fff', bg = C.red, rotate = -3, size = 52, style }) => {
  const frame = useCurrentFrame();
  const p = ramp(frame, from, 10, EASE.snap);
  const scale = interpolate(p, [0, 0.7, 1], [1.9, 0.94, 1]);
  return (
    <div
      style={{
        display: 'inline-block',
        opacity: frame < from ? 0 : Math.min(1, p * 3),
        scale: String(scale),
        rotate: `${rotate}deg`,
        background: bg,
        color,
        fontFamily: FONT.sans,
        fontWeight: 700,
        fontSize: size,
        padding: `${size * 0.22}px ${size * 0.5}px`,
        borderRadius: size * 0.3,
        boxShadow: `0 10px 0 ${C.shadow}`,
        whiteSpace: 'nowrap',
        ...style,
      }}
    >
      {text}
    </div>
  );
};
