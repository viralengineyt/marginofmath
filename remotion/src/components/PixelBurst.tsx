// Pixel-art effects from pixelfx (https://github.com/patch-gg/pixelfx, MIT), vendored in src/vendor/pixelfx.
// Each frame rebuilds the effect from its seed and steps it to that moment, so any frame renders the same
// way no matter which order Remotion renders frames in.
import React, { useLayoutEffect, useRef } from 'react';
import { useCurrentFrame, useVideoConfig } from 'remotion';
import { clearFrame, composite, createFrame, createFx } from '../vendor/pixelfx/core/index.js';
import * as collectBurst from '../vendor/pixelfx/fx/pickups/collect-burst.js';
import * as coinCollect from '../vendor/pixelfx/fx/ui/coin-collect.js';

export const PIXEL_FX = { collectBurst, coinCollect } as const;

type FxModule = { meta: { size: [number, number]; origin: [number, number]; duration: number } };

export const PixelBurst: React.FC<{
  fx: keyof typeof PIXEL_FX;
  from: number;
  x: number;
  y: number;
  pixel?: number;
  seed?: number;
  options?: Record<string, unknown>;
}> = ({ fx, from, x, y, pixel = 6, seed = 7, options = {} }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const ref = useRef<HTMLCanvasElement>(null);
  const mod = PIXEL_FX[fx] as unknown as FxModule;
  const [w, h] = mod.meta.size;
  const [ox, oy] = mod.meta.origin;
  const t = (frame - from) / fps;
  const live = t >= 0 && t <= mod.meta.duration;

  useLayoutEffect(() => {
    const canvas = ref.current;
    if (!canvas || !live) return;
    const inst = createFx(mod, { seed, ...options });
    const steps = Math.round(t * 120);
    for (let s = 0; s < steps; s++) inst.update(1 / 120);
    const f = createFrame(w, h, -ox, -oy);
    clearFrame(f);
    inst.draw(f);
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    const img = ctx.createImageData(w, h);
    composite(f, img.data, null);
    ctx.putImageData(img, 0, 0);
  }, [frame, live, mod, ox, oy, seed, t, w, h, options]);

  if (!live) return null;
  return (
    <canvas
      ref={ref}
      width={w}
      height={h}
      style={{
        position: 'absolute',
        left: x - ox * pixel,
        top: y - oy * pixel,
        width: w * pixel,
        height: h * pixel,
        imageRendering: 'pixelated',
        pointerEvents: 'none',
      }}
    />
  );
};
