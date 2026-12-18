// The road world: sky, skyline, two lanes, roadside trees and lamps, and the price cards each person walks into.
import React, { useMemo } from 'react';
import { rng } from '../anim';
import { C, FONT } from '../theme';
import {
  ACCENT,
  CAM,
  FAR_Z,
  GAIN,
  HIT_Z,
  LANE,
  LOSS,
  WALKER_Z,
  laneX,
  money,
  project,
  type Event,
} from './world';

const INK = '#1C1B19';
const NEAR = 1.05;
const ROAD = '#ECE6D8';
const GRASS = '#E2E9CF';
const fog = (z: number) => Math.max(0, Math.min(1, (FAR_Z - z) / 6));
// props fade out as they pass the camera, so nothing huge sweeps across the frame
const nearFade = (z: number) => Math.max(0, Math.min(1, (z - 1.7) / 1.1));

const quad = (pts: { sx: number; sy: number }[]) => pts.map((p) => `${p.sx.toFixed(1)},${p.sy.toFixed(1)}`).join(' ');

const Skyline: React.FC = () => {
  const blocks = useMemo(() => {
    const r = rng(41);
    const out: { x: number; w: number; h: number; win: number }[] = [];
    let x = -20;
    while (x < 1100) {
      const w = 70 + r() * 90;
      out.push({ x, w, h: 70 + r() * 170, win: r() });
      x += w + 6 + r() * 20;
    }
    return out;
  }, []);
  const base = CAM.horizon;
  return (
    <g>
      <circle cx={830} cy={base - 150} r={74} fill={C.hilite} opacity={0.85} />
      {blocks.map((b, i) => (
        <g key={i}>
          <rect x={b.x} y={base - b.h} width={b.w} height={b.h} fill="#DDE3EE" stroke={INK} strokeOpacity={0.35} strokeWidth={3} />
          {Array.from({ length: Math.floor((b.h - 30) / 34) }).map((_, row) =>
            Array.from({ length: Math.floor((b.w - 20) / 30) }).map((__, col) =>
              (row * 7 + col * 3 + Math.floor(b.win * 10)) % 3 === 0 ? (
                <rect key={`${row}-${col}`} x={b.x + 14 + col * 30} y={base - b.h + 18 + row * 34} width={14} height={16} fill="#FFFFFF" opacity={0.75} />
              ) : null,
            ),
          )}
        </g>
      ))}
      <rect x={0} y={base - 6} width={1080} height={6} fill={INK} opacity={0.25} />
    </g>
  );
};

const Tree: React.FC<{ x: number; z: number }> = ({ x, z }) => {
  const foot = project(x, 0, z);
  const top = project(x, 2.4, z);
  const k = foot.k;
  return (
    <g opacity={fog(z) * nearFade(z)}>
      <ellipse cx={foot.sx} cy={foot.sy} rx={0.55 * k} ry={0.12 * k} fill="rgba(27,28,32,0.12)" />
      <rect x={foot.sx - 0.07 * k} y={top.sy + 0.5 * k} width={0.14 * k} height={foot.sy - top.sy - 0.5 * k} fill="#8A6A4F" stroke={INK} strokeWidth={Math.max(1, 0.03 * k)} />
      <circle cx={foot.sx} cy={top.sy + 0.35 * k} r={0.62 * k} fill="#9CC28B" stroke={INK} strokeWidth={Math.max(1, 0.035 * k)} />
      <circle cx={foot.sx - 0.18 * k} cy={top.sy + 0.18 * k} r={0.2 * k} fill="#B5D3A5" />
    </g>
  );
};

const Lamp: React.FC<{ x: number; z: number; side: number }> = ({ x, z, side }) => {
  const foot = project(x, 0, z);
  const top = project(x, 2.9, z);
  const arm = project(x - side * 0.5, 2.9, z);
  const k = foot.k;
  const w = Math.max(1, 0.05 * k);
  return (
    <g opacity={fog(z) * nearFade(z)}>
      <line x1={foot.sx} y1={foot.sy} x2={top.sx} y2={top.sy} stroke={INK} strokeWidth={w * 1.6} strokeLinecap="round" />
      <line x1={top.sx} y1={top.sy} x2={arm.sx} y2={arm.sy} stroke={INK} strokeWidth={w * 1.6} strokeLinecap="round" />
      <ellipse cx={arm.sx} cy={arm.sy + 0.07 * k} rx={0.16 * k} ry={0.08 * k} fill={C.hilite} stroke={INK} strokeWidth={w} />
    </g>
  );
};

type Prop = { kind: 'tree' | 'lamp' | 'bush'; x: number; z: number; side: number };

/** Roadside props that repeat along the road; `distance` is how far the camera has travelled. */
export const roadside = (distance: number): Prop[] => {
  const out: Prop[] = [];
  const period = 4.2;
  const count = Math.ceil(FAR_Z / period) + 1;
  for (let i = 0; i < count; i++) {
    for (const side of [-1, 1]) {
      const offset = side < 0 ? 0 : period / 2;
      const span = count * period;
      const z = ((((i * period + offset - distance) % span) + span) % span) + NEAR;
      const n = Math.floor((distance - offset) / span) * count + i;
      const kind = (n + (side < 0 ? 0 : 1)) % 3 === 0 ? 'lamp' : 'tree';
      out.push({ kind, side, x: side * (LANE.center + LANE.half + (kind === 'lamp' ? 0.35 : 1.25)), z });
    }
    const mz = ((((i * period + 1.3 - distance) % (count * period)) + count * period) % (count * period)) + NEAR;
    // median bushes stay behind Finley, who stands on the median
    if (mz > WALKER_Z + 0.8) out.push({ kind: 'bush', side: 0, x: 0, z: mz });
  }
  return out.sort((a, b) => b.z - a.z);
};

const Bush: React.FC<{ z: number }> = ({ z }) => {
  const p = project(0, 0.22, z);
  const k = p.k;
  return (
    <g opacity={fog(z)}>
      <ellipse cx={p.sx} cy={p.sy} rx={0.28 * k} ry={0.2 * k} fill="#A9CB97" stroke={INK} strokeWidth={Math.max(1, 0.03 * k)} />
    </g>
  );
};

export const PropsLayer: React.FC<{ props: Prop[] }> = ({ props }) => (
  <svg width={1080} height={1920} style={{ position: 'absolute', left: 0, top: 0 }}>
    {props.map((p, i) =>
      p.kind === 'tree' ? <Tree key={i} x={p.x} z={p.z} /> : p.kind === 'lamp' ? <Lamp key={i} x={p.x} z={p.z} side={p.side} /> : <Bush key={i} z={p.z} />,
    )}
  </svg>
);

/** Sky, skyline, grass, the two lanes with moving dashes, and the start line. */
export const Ground: React.FC<{ distance: number; dim: number[]; glow: number[] }> = ({ distance, dim, glow }) => {
  const lanes = [0, 1].map((i) => {
    const x = laneX(i);
    return {
      poly: quad([project(x - LANE.half, 0, NEAR), project(x + LANE.half, 0, NEAR), project(x + LANE.half, 0, 400), project(x - LANE.half, 0, 400)]),
      left: [project(x - LANE.half, 0, NEAR), project(x - LANE.half, 0, 400)],
      right: [project(x + LANE.half, 0, NEAR), project(x + LANE.half, 0, 400)],
    };
  });
  const dashes: string[][] = [[], []];
  const period = 2.4;
  for (let i = 0; i < 18; i++) {
    const z0 = ((((i * period - distance) % (18 * period)) + 18 * period) % (18 * period)) + NEAR;
    const z1 = z0 + 0.9;
    [0, 1].forEach((l) => {
      const x = laneX(l);
      dashes[l].push(quad([project(x - 0.035, 0, z0), project(x + 0.035, 0, z0), project(x + 0.035, 0, z1), project(x - 0.035, 0, z1)]));
    });
  }
  // start line: a checkered strip just in front of the walkers when the story begins
  const startZ = WALKER_Z + 0.45 - distance;
  const checks: { pts: string; dark: boolean }[] = [];
  if (startZ > NEAR) {
    [0, 1].forEach((l) => {
      const x0 = laneX(l) - LANE.half;
      const cols = 8;
      const w = (LANE.half * 2) / cols;
      for (let r = 0; r < 2; r++) {
        for (let c = 0; c < cols; c++) {
          const za = startZ + r * 0.16;
          const zb = za + 0.16;
          checks.push({
            pts: quad([project(x0 + c * w, 0, za), project(x0 + (c + 1) * w, 0, za), project(x0 + (c + 1) * w, 0, zb), project(x0 + c * w, 0, zb)]),
            dark: (r + c) % 2 === 0,
          });
        }
      }
    });
  }
  return (
    <svg width={1080} height={1920} style={{ position: 'absolute', left: 0, top: 0 }}>
      <defs>
        <linearGradient id="sky" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#F6F2E8" />
          <stop offset="1" stopColor="#EEE6D3" />
        </linearGradient>
      </defs>
      <rect x={0} y={0} width={1080} height={CAM.horizon} fill="url(#sky)" />
      <Skyline />
      <rect x={0} y={CAM.horizon} width={1080} height={1920 - CAM.horizon} fill={GRASS} />
      {lanes.map((ln, i) => (
        <g key={i}>
          <polygon points={ln.poly} fill={ROAD} />
          {glow[i] > 0 ? <polygon points={ln.poly} fill={C.hilite} opacity={0.55 * glow[i]} /> : null}
          <line x1={ln.left[0].sx} y1={ln.left[0].sy} x2={ln.left[1].sx} y2={ln.left[1].sy} stroke={INK} strokeWidth={5} />
          <line x1={ln.right[0].sx} y1={ln.right[0].sy} x2={ln.right[1].sx} y2={ln.right[1].sy} stroke={INK} strokeWidth={5} />
          {dashes[i].map((d, j) => (
            <polygon key={j} points={d} fill={ACCENT[i]} opacity={0.55} />
          ))}
          {dim[i] > 0 ? <polygon points={ln.poly} fill={C.paper} opacity={0.6 * dim[i]} /> : null}
        </g>
      ))}
      {checks.map((c, i) => (
        <polygon key={i} points={c.pts} fill={c.dark ? INK : '#FFFFFF'} opacity={0.85} />
      ))}
    </svg>
  );
};

/** A price card floating over a lane; each person walks into theirs at the moment it is spoken. */
export const PriceCard: React.FC<{ ev: Event; z: number; currency: string }> = ({ ev, z, currency }) => {
  if (z <= HIT_Z || z > FAR_Z) return null;
  const c = project(laneX(ev.path), 1.3, z);
  const width = 1.25 * c.k;
  const scale = width / 420;
  const loss = ev.amount < 0;
  return (
    <div
      style={{
        position: 'absolute',
        left: c.sx - 210,
        top: c.sy - 120,
        width: 420,
        height: 240,
        scale: String(scale),
        opacity: fog(z),
        background: '#FFFFFF',
        border: `8px solid ${INK}`,
        borderRadius: 34,
        boxShadow: `0 14px 0 ${loss ? LOSS : GAIN}`,
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        justifyContent: 'center',
        gap: 6,
        textAlign: 'center',
      }}
    >
      <div style={{ fontFamily: FONT.sans, fontWeight: 600, fontSize: 44, color: C.ink, lineHeight: 1.05, padding: '0 20px' }}>{ev.label}</div>
      <div style={{ fontFamily: FONT.sans, fontWeight: 700, fontSize: 84, color: loss ? LOSS : GAIN, lineHeight: 1 }}>
        {money(ev.amount, currency, true)}
      </div>
    </div>
  );
};
