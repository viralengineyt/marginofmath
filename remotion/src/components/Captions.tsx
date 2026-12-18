// Word-by-word captions. The fill technique (each word revealed left to right by a soft mask while it is spoken,
// then settling to ink) follows video-shotcraft's KaraokeFillSync demo
// (https://github.com/Vincentwei1021/video-shotcraft, Apache License 2.0); the layout and colours are ours.
import React from 'react';
import { interpolate, useCurrentFrame, useVideoConfig } from 'remotion';
import { ramp } from '../anim';
import { C, EASE, FONT, SAFE } from '../theme';
import type { CaptionChunk } from '../types';

const FEATHER = 5;

const Word: React.FC<{ text: string; start: number; end: number; frame: number; fps: number; accent: string }> = ({
  text,
  start,
  end,
  frame,
  fps,
  accent,
}) => {
  const f0 = start * fps;
  const f1 = Math.max(f0 + 2, end * fps);
  const p = interpolate(frame, [f0, f1], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' });
  const edge = p * (100 + FEATHER * 2) - FEATHER;
  const mask = `linear-gradient(90deg, #000 ${(edge - FEATHER).toFixed(2)}%, transparent ${(edge + FEATHER).toFixed(2)}%)`;
  const active = frame >= f0 - 1 && frame < f1 + 6;
  const hi = active ? Math.min(ramp(frame, f0 - 2, 5), 1 - ramp(frame, f1 + 2, 6)) : 0;
  return (
    <span style={{ position: 'relative', display: 'inline-block', margin: '0 12px' }}>
      <span
        style={{
          position: 'absolute',
          left: -8,
          right: -8,
          top: '18%',
          bottom: '6%',
          background: C.hilite,
          borderRadius: 10,
          opacity: hi,
          scale: `${0.85 + 0.15 * hi} 1`,
          transformOrigin: 'left center',
        }}
      />
      <span style={{ position: 'relative', color: 'rgba(27,28,32,0.28)' }}>{text}</span>
      {p > 0 ? (
        <span style={{ position: 'absolute', inset: 0, color: accent, WebkitMaskImage: mask, maskImage: mask }}>{text}</span>
      ) : null}
    </span>
  );
};

export const Captions: React.FC<{ chunks: CaptionChunk[]; hideFrom?: number; hideBefore?: number }> = ({ chunks, hideFrom, hideBefore }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const t = frame / fps;
  if (hideFrom !== undefined && frame >= hideFrom) return null;
  if (hideBefore !== undefined && frame < hideBefore) return null;
  const chunk = chunks.find((c) => t >= c.start - 0.04 && t < c.end + 0.02);
  if (!chunk) return null;
  const f0 = Math.round(chunk.start * fps);
  const pop = ramp(frame, f0 - 2, 7, EASE.snap);
  const words = chunk.words.length ? chunk.words : [{ word: chunk.text, start: chunk.start, end: chunk.end }];
  const accent = chunk.isMarginRule ? C.red : C.ink;
  return (
    <div
      style={{
        position: 'absolute',
        left: 40,
        right: 40,
        top: SAFE.captionY - 70,
        display: 'flex',
        justifyContent: 'center',
        flexWrap: 'wrap',
        textAlign: 'center',
        fontFamily: FONT.sans,
        fontWeight: 700,
        fontSize: words.length > 3 ? 64 : 72,
        lineHeight: 1.18,
        letterSpacing: '-0.01em',
        opacity: pop,
        translate: `0px ${(1 - pop) * 18}px`,
        scale: String(0.94 + 0.06 * pop),
      }}
    >
      {words.map((w, i) => (
        <Word key={i} text={w.word} start={w.start} end={w.end} frame={frame} fps={fps} accent={accent} />
      ))}
    </div>
  );
};
