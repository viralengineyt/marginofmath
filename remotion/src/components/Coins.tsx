import React from 'react';
import { useCurrentFrame } from 'remotion';
import { COIN_R, SCALE } from '../physics';
import { C, FONT } from '../theme';
import type { CoinTrack } from '../types';

const Coin: React.FC<{ x: number; y: number; a: number; r: number }> = ({ x, y, a, r }) => (
  <div
    style={{
      position: 'absolute',
      left: x - r,
      top: y - r,
      width: r * 2,
      height: r * 2,
      borderRadius: '50%',
      background: `radial-gradient(circle at 35% 30%, #FFF4BC 0%, #F5B92C 38%, ${C.gold} 62%, ${C.goldDark} 100%)`,
      border: `3px solid ${C.goldDark}`,
      boxSizing: 'border-box',
      rotate: `${a}rad`,
      display: 'flex',
      alignItems: 'center',
      justifyContent: 'center',
      fontFamily: FONT.sans,
      fontWeight: 700,
      fontSize: r * 1.15,
      color: C.goldDark,
    }}
  >
    $
  </div>
);

/** Plays back a precomputed Rapier pile from `startFrame`, then rests on its last frame. */
export const CoinPile: React.FC<{ tracks: CoinTrack[]; startFrame: number; scale?: number }> = ({
  tracks,
  startFrame,
  scale = 1,
}) => {
  const frame = useCurrentFrame();
  const i = frame - startFrame;
  if (i < 0) return null;
  const r = COIN_R * SCALE * scale;
  return (
    <>
      {tracks.map((t, k) => {
        const j = Math.min(i, t.x.length - 1);
        return <Coin key={k} x={t.x[j] * scale} y={t.y[j] * scale} a={t.a[j]} r={r} />;
      })}
    </>
  );
};
