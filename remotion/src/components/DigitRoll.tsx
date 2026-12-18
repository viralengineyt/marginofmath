// Odometer-style number roll.
// Adapted from video-shotcraft (https://github.com/Vincentwei1021/video-shotcraft), assets/lib/DigitRoll.tsx,
// Copyright the video-shotcraft authors, Apache License 2.0. Changes: props for font and weight, and a
// per-digit stagger that keeps the whole roll inside `len` frames.
import React from 'react';
import { Easing, interpolate, useCurrentFrame } from 'remotion';

const DIGITS = '0123456789';

export const DigitRoll: React.FC<{
  value: string;
  from: number;
  fontSize: number;
  color: string;
  fontFamily: string;
  fontWeight?: number;
  len?: number;
}> = ({ value, from, fontSize, color, fontFamily, fontWeight = 700, len = 26 }) => {
  const frame = useCurrentFrame();
  const lineH = fontSize * 1.15;
  const digits = value.split('').filter((ch) => DIGITS.includes(ch)).length || 1;
  const stagger = Math.min(4, Math.max(1, Math.floor((len * 0.4) / digits)));
  let k = -1;
  return (
    <span style={{ display: 'inline-flex', overflow: 'hidden', height: lineH, verticalAlign: 'bottom', fontFamily, fontWeight }}>
      {value.split('').map((ch, i) => {
        const target = DIGITS.indexOf(ch);
        if (target < 0) {
          return (
            <span key={i} style={{ fontSize, lineHeight: `${lineH}px`, color }}>
              {ch}
            </span>
          );
        }
        k += 1;
        const t = interpolate(frame, [from + k * stagger, from + k * stagger + len - stagger * (digits - 1)], [0, 1], {
          extrapolateLeft: 'clamp',
          extrapolateRight: 'clamp',
          easing: Easing.bezier(0.25, 0.8, 0.25, 1),
        });
        const offset = (10 + target) * t * lineH;
        return (
          <span key={i} style={{ display: 'inline-block', height: lineH }}>
            <span style={{ display: 'block', translate: `0px ${-offset}px` }}>
              {(DIGITS + DIGITS).split('').map((d, j) => (
                <span
                  key={j}
                  style={{ display: 'block', fontSize, lineHeight: `${lineH}px`, color, fontVariantNumeric: 'tabular-nums' }}
                >
                  {d}
                </span>
              ))}
            </span>
          </span>
        );
      })}
    </span>
  );
};
