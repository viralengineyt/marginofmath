import React from 'react';
import { Img, staticFile, useCurrentFrame, useVideoConfig } from 'remotion';
import { ramp } from '../anim';
import type { Beat, FinleyPose, Outro } from '../types';

/** Speech level (0..1) at a frame, from the beat (or outro) envelope the bridge measured. */
export const levelAt = (frame: number, fps: number, beats: Beat[], outro: Outro) => {
  const t = frame / fps;
  if (t >= outro.start) {
    const i = Math.floor((t - outro.start) * fps);
    return outro.levels[i] ?? 0;
  }
  const b = beats.find((x) => t >= x.start && t < x.end);
  if (!b) return 0;
  const i = Math.floor((t - b.start) * fps);
  return b.levels[i] ?? 0;
};

/**
 * Finley, the channel mascot, drawn by the existing Python rig (exported per pose, mouth open and closed).
 * Here he breathes, sways a little, switches poses with a short cross-fade, and talks with the voice envelope.
 */
export const Finley: React.FC<{
  pose: string;
  prevPose?: string;
  poseFrom: number;
  sprites: Record<string, FinleyPose>;
  level: number;
  height: number;
  flip?: boolean;
  style?: React.CSSProperties;
}> = ({ pose, prevPose, poseFrom, sprites, level, height, flip, style }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const sp = sprites[pose] ?? sprites.neutral ?? Object.values(sprites)[0];
  const prev = prevPose ? sprites[prevPose] : undefined;
  if (!sp) return null;
  const mix = prev && prev !== sp ? ramp(frame, poseFrom, 8) : 1;
  const open = level > 0.3;
  const breathe = Math.sin((frame / fps) * Math.PI * 0.9);
  const sway = Math.sin((frame / fps) * Math.PI * 0.45 + 1.1);
  const width = height * (480 / 760);
  const layer = (p: FinleyPose, opacity: number) => (
    <Img
      src={staticFile(open ? p.open : p.closed)}
      style={{ position: 'absolute', left: 0, bottom: 0, width, height, opacity }}
    />
  );
  return (
    <div
      style={{
        position: 'absolute',
        width,
        height,
        transformOrigin: '50% 100%',
        scale: `${flip ? -1 : 1} ${1 + 0.012 * breathe}`,
        rotate: `${0.7 * sway}deg`,
        ...style,
      }}
    >
      {prev && mix < 1 ? layer(prev, 1 - mix) : null}
      {layer(sp, mix)}
    </div>
  );
};
