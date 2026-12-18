import React from 'react';
import { useCurrentFrame, useVideoConfig } from 'remotion';
import { ramp } from '../anim';
import { C, EASE, FONT, SAFE } from '../theme';
import type { Outro } from '../types';

// Two-part series marks (engine/agents/series.py). The part tag is on screen from frame 0,
// so it is part of the feed poster; Part 1 ends with a card naming what Part 2 works out.

export const PartTag: React.FC<{ part: number }> = ({ part }) => (
  <div
    style={{
      position: 'absolute',
      left: 56,
      top: SAFE.top - 84,
      background: part === 1 ? C.blue : C.red,
      color: '#fff',
      fontFamily: FONT.sans,
      fontWeight: 700,
      fontSize: 42,
      letterSpacing: '0.04em',
      padding: '8px 22px',
      borderRadius: 14,
      rotate: '-3deg',
      boxShadow: `0 8px 0 ${C.shadow}`,
    }}
  >
    PART {part}
  </div>
);

export const NextPartCard: React.FC<{ outro: Outro; text: string }> = ({ outro, text }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const from = Math.round((outro.start + 0.5) * fps);
  if (!text || frame < from) return null;
  const p = ramp(frame, from, 14, EASE.snap);
  return (
    <div
      style={{
        position: 'absolute',
        left: 410,
        right: 50,
        top: 1000,
        opacity: Math.min(1, p * 2),
        translate: `${(1 - p) * 120}px 0px`,
        rotate: '1.5deg',
        background: C.card,
        border: `6px solid ${C.blue}`,
        borderRadius: 24,
        boxShadow: `0 12px 0 ${C.shadow}`,
        padding: '18px 24px 22px',
      }}
    >
      <div style={{ fontFamily: FONT.sans, fontWeight: 700, fontSize: 36, color: C.blue, letterSpacing: '0.05em' }}>PART 2 NEXT</div>
      <div style={{ fontFamily: FONT.sans, fontWeight: 600, fontSize: 48, color: C.ink, lineHeight: 1.12, marginTop: 6 }}>{text}</div>
    </div>
  );
};
