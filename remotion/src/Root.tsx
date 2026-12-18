import React from 'react';
import { Composition, continueRender, delayRender, staticFile, type CalculateMetadataFunction } from 'remotion';
import { MarginShort } from './MarginShort';
import { TwoPathsShort, isTwoPaths } from './twopaths/TwoPathsShort';
import { simulatePiles } from './physics';
import { PILE } from './Scenes';
import { fontsReady } from './theme';
import type { ShortProps } from './types';

const fontHandle = delayRender('fonts');
fontsReady.then(() => continueRender(fontHandle));

const coinsFor = (label: string) => {
  const m = label.match(/(\d+(?:\.\d+)?)/g);
  const money = label.match(/[$€£₹]\s*(\d+(?:\.\d+)?)/);
  const n = money ? Number(money[1]) : m ? Number(m[m.length - 1]) : 6;
  return Math.max(3, Math.min(14, Math.round(n)));
};

const calculateMetadata: CalculateMetadataFunction<ShortProps> = async ({ props }) => {
  // props come from public/run/props.json unless passed on the command line
  let p = props;
  if (!p.beats?.length) {
    const res = await fetch(staticFile('run/props.json'));
    p = (await res.json()) as ShortProps;
  }
  const hook = p.beats.find((b) => b.role === 'hook');
  let physics: ShortProps['physics'] = null;
  if (hook && hook.choices.length >= 2 && !isTwoPaths(p)) {
    const tracks = await simulatePiles(
      hook.choices.slice(0, 2).map((c, i) => ({ count: coinsFor(c), width: PILE.w, height: PILE.h, seed: 11 + i * 7 })),
      p.fps,
      4,
    );
    const start = Math.round((hook.start + 0.25) * p.fps);
    physics = { cards: tracks.map((coins, i) => ({ coins, startFrame: start + i * 6 })) };
  }
  return {
    durationInFrames: Math.max(1, Math.round(p.durationSec * p.fps)),
    fps: p.fps,
    width: p.width,
    height: p.height,
    props: { ...p, physics },
  };
};

const empty: ShortProps = {
  fps: 60,
  width: 1080,
  height: 1920,
  durationSec: 1,
  title: '',
  audio: 'run/audio.m4a',
  beats: [],
  captions: [],
  outro: { start: 0, end: 1, ruleText: '', loopText: '', levels: [] },
  finley: {},
  manim: {},
};

/** Picks the template from the props: the two-paths story when the bridge asks for it, else the classic Short. */
const ShortByFormat: React.FC<ShortProps> = (props) => (isTwoPaths(props) ? <TwoPathsShort {...props} /> : <MarginShort {...props} />);

export const RemotionRoot: React.FC = () => (
  <Composition
    id="MarginShort"
    component={ShortByFormat}
    durationInFrames={60}
    fps={60}
    width={1080}
    height={1920}
    defaultProps={empty}
    calculateMetadata={calculateMetadata}
  />
);
