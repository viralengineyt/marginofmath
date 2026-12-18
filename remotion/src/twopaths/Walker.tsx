// The two people of a two-paths Short, seen from behind as they walk their lane.
// Drawn in the same flat, ink-outlined style as Finley; not based on any game or existing character.
import React from 'react';

const INK = '#1C1B19';
const SKIN = '#FFFFFF';
const PANTS = '#3B3F4A';

export type WalkerLook = { sweater: string; hair: string; style: 'bun' | 'crop' };

export const LOOKS: WalkerLook[] = [
  { sweater: '#E07A3F', hair: '#4A2E22', style: 'bun' },
  { sweater: '#5B5BD6', hair: '#1C1B19', style: 'crop' },
];

const Limb: React.FC<{ x1: number; y1: number; x2: number; y2: number; w: number; color: string }> = ({ x1, y1, x2, y2, w, color }) => (
  <>
    <line x1={x1} y1={y1} x2={x2} y2={y2} stroke={INK} strokeWidth={w + 12} strokeLinecap="round" />
    <line x1={x1} y1={y1} x2={x2} y2={y2} stroke={color} strokeWidth={w} strokeLinecap="round" />
  </>
);

/** Feet at (x, y) on screen; `phase` is the walk cycle in radians, `stride` 0 (standing) to 1 (walking). */
export const Walker: React.FC<{
  x: number;
  y: number;
  height: number;
  look: WalkerLook;
  phase: number;
  stride: number;
  breathe: number;
  opacity?: number;
}> = ({ x, y, height, look, phase, stride, breathe, opacity = 1 }) => {
  const s = height / 420;
  const swing = Math.sin(phase) * 24 * stride;
  const bob = -Math.abs(Math.cos(phase)) * 9 * stride + breathe * 2;
  const hip = { y: 262 };
  const leg = (side: number, a: number) => {
    const rad = (a * Math.PI) / 180;
    const len = 140;
    const fx = 100 + side * 18 + Math.sin(rad) * 20;
    const fy = hip.y + Math.cos(rad) * len - Math.max(0, Math.sin(rad)) * 14 * stride;
    return { fx, fy };
  };
  const l = leg(-1, swing);
  const r = leg(1, -swing);
  const arm = (side: number, a: number) => {
    const rad = (a * Math.PI) / 180;
    const sx = 100 + side * 44;
    return { sx, sy: 158, hx: sx + side * 14 + Math.sin(rad) * 26, hy: 158 + Math.cos(rad) * 92 };
  };
  const la = arm(-1, -swing * 0.9);
  const ra = arm(1, swing * 0.9);
  return (
    <svg
      width={200 * s}
      height={420 * s}
      viewBox="0 0 200 420"
      style={{ position: 'absolute', left: x - 100 * s, top: y - 412 * s, opacity, overflow: 'visible' }}
    >
      <ellipse cx={100} cy={412} rx={62} ry={11} fill="rgba(27,28,32,0.16)" />
      <g transform={`translate(0 ${bob})`}>
        {/* legs and shoes */}
        <Limb x1={82} y1={hip.y} x2={l.fx} y2={l.fy} w={30} color={PANTS} />
        <Limb x1={118} y1={hip.y} x2={r.fx} y2={r.fy} w={30} color={PANTS} />
        <ellipse cx={l.fx} cy={l.fy + 6} rx={22} ry={12} fill={INK} />
        <ellipse cx={r.fx} cy={r.fy + 6} rx={22} ry={12} fill={INK} />
        {/* sweater */}
        <rect x={52} y={134} width={96} height={140} rx={34} fill={look.sweater} stroke={INK} strokeWidth={7} />
        <path d="M60 252 Q100 262 140 252" stroke={INK} strokeOpacity={0.35} strokeWidth={5} fill="none" />
        {/* arms */}
        <Limb x1={la.sx} y1={la.sy} x2={la.hx} y2={la.hy} w={24} color={look.sweater} />
        <Limb x1={ra.sx} y1={ra.sy} x2={ra.hx} y2={ra.hy} w={24} color={look.sweater} />
        <circle cx={la.hx} cy={la.hy + 6} r={13} fill={SKIN} stroke={INK} strokeWidth={6} />
        <circle cx={ra.hx} cy={ra.hy + 6} r={13} fill={SKIN} stroke={INK} strokeWidth={6} />
        {/* neck and head, from behind */}
        <rect x={86} y={118} width={28} height={24} fill={SKIN} stroke={INK} strokeWidth={6} />
        <circle cx={46} cy={86} r={11} fill={SKIN} stroke={INK} strokeWidth={6} />
        <circle cx={154} cy={86} r={11} fill={SKIN} stroke={INK} strokeWidth={6} />
        <circle cx={100} cy={80} r={54} fill={SKIN} stroke={INK} strokeWidth={7} />
        {look.style === 'bun' ? (
          <>
            <path d="M48 84 Q46 26 100 26 Q154 26 152 84 Q150 118 100 120 Q50 118 48 84 Z" fill={look.hair} stroke={INK} strokeWidth={7} />
            <circle cx={100} cy={26} r={24} fill={look.hair} stroke={INK} strokeWidth={7} />
            <path d="M76 60 Q100 52 124 60" stroke="#fff" strokeOpacity={0.18} strokeWidth={6} fill="none" />
          </>
        ) : (
          <>
            <path d="M47 78 Q48 24 100 24 Q152 24 153 78 Q150 108 100 110 Q50 108 47 78 Z" fill={look.hair} stroke={INK} strokeWidth={7} />
            <path d="M70 46 Q100 36 130 46" stroke="#fff" strokeOpacity={0.14} strokeWidth={6} fill="none" />
          </>
        )}
      </g>
    </svg>
  );
};
