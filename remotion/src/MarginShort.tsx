import React from 'react';
import { Audio } from '@remotion/media';
import { AbsoluteFill, Freeze, staticFile, useCurrentFrame, useVideoConfig } from 'remotion';
import { ramp } from './anim';
import { Camera, shotPlan } from './components/Camera';
import { Captions } from './components/Captions';
import { Finley, levelAt } from './components/Finley';
import { Paper } from './components/Ink';
import { NextPartCard, PartTag } from './components/Series';
import {
  ChoiceCards,
  EscalationScene,
  HookScene,
  MarginRuleScene,
  PauseScene,
  PayoffScene,
  RevelationScene,
} from './Scenes';
import { EASE } from './theme';
import type { Beat, ShortProps } from './types';

const Within: React.FC<{ from: number; to: number; children: React.ReactNode }> = ({ from, to, children }) => {
  const frame = useCurrentFrame();
  return frame >= from && frame < to ? <>{children}</> : null;
};

/** The last half second fades back to the first frame, so the Short loops without a jump. */
const LoopPoster: React.FC<{ props: ShortProps }> = ({ props }) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const len = Math.round(0.5 * fps);
  const from = durationInFrames - len;
  if (frame < from) return null;
  const hook = props.beats.find((b) => b.role === 'hook');
  const escalation = props.beats.find((b) => b.role === 'escalation');
  if (!hook) return null;
  const op = ramp(frame, from, len - 1, EASE.inOut);
  return (
    <AbsoluteFill style={{ opacity: op }}>
      <Freeze frame={0}>
        <Paper durationInFrames={durationInFrames} push={0.025}>
          <AbsoluteFill>
            {hook.choices.length >= 2 ? (
              <ChoiceCards choices={hook.choices} hook={hook} escalation={escalation} physics={props.physics ?? null} />
            ) : null}
            <HookScene beat={hook} title={props.title} coldOpen={props.edit?.coldOpen !== false} />
          </AbsoluteFill>
        </Paper>
      </Freeze>
    </AbsoluteFill>
  );
};

const FinleyLayer: React.FC<{ props: ShortProps }> = ({ props }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const t = frame / fps;
  const { beats, outro, finley } = props;
  const idx = beats.findIndex((b) => t >= b.start && t < b.end);
  const inOutro = t >= outro.start;
  const beat: Beat | undefined = idx >= 0 ? beats[idx] : undefined;
  if (!inOutro && (!beat || beat.role === 'hook')) return null;
  const pose = inOutro ? (finley.confident_rule ? 'confident_rule' : 'confident') : beat!.pose;
  const prev = inOutro ? beats[beats.length - 1]?.pose : idx > 0 ? beats[idx - 1].pose : undefined;
  const poseFrom = Math.round((inOutro ? outro.start : beat!.start) * fps);
  const firstShown = beats.find((b) => b.role !== 'hook');
  const enter = ramp(frame, Math.round((firstShown?.start ?? 0) * fps), 22, EASE.out);
  const onRight = !inOutro && beat?.role === 'revelation' && beat.chart?.side === 'left';
  const big = beat?.role === 'pause';
  const height = inOutro ? 540 : big ? 720 : 640;
  const left = inOutro ? 40 : onRight ? 1080 - 30 - height * (480 / 760) : big ? 150 : 30;
  const bottom = inOutro ? 1330 : 1320;
  return (
    <Finley
      pose={pose}
      prevPose={prev}
      poseFrom={poseFrom}
      sprites={finley}
      level={levelAt(frame, fps, beats, outro)}
      height={height}
      flip={onRight}
      style={{ left, top: bottom - height + (1 - enter) * 300, opacity: enter }}
    />
  );
};

export const MarginShort: React.FC<ShortProps> = (props) => {
  const { fps, durationInFrames } = useVideoConfig();
  const { beats, outro, captions, physics, manim } = props;
  const hook = beats.find((b) => b.role === 'hook');
  const escalation = beats.find((b) => b.role === 'escalation');
  const payoff = beats.find((b) => b.role === 'payoff');
  const chartBeat = beats.find((b) => b.chart);
  const delta = chartBeat?.chart?.deltaCallout ?? '';
  const coldOpen = props.edit?.coldOpen !== false;
  const cuts = React.useMemo(() => shotPlan(props), [props.beats, props.captions, props.outro]);
  return (
    <AbsoluteFill>
    <Paper durationInFrames={durationInFrames} push={0.025}>
      <AbsoluteFill>
        <Camera cuts={cuts} enabled={props.edit?.camera !== false}>
        {hook && hook.choices.length >= 2 ? (
          <ChoiceCards choices={hook.choices} hook={hook} escalation={escalation} physics={physics ?? null} />
        ) : null}
        {beats.map((b, i) => {
          const t = { beat: b };
          const scene =
            b.role === 'hook' ? <HookScene {...t} title={props.title} coldOpen={coldOpen} />
            : b.role === 'pause' ? <PauseScene {...t} />
            : b.role === 'revelation' ? <RevelationScene {...t} manim={manim} />
            : b.role === 'payoff' ? <PayoffScene {...t} delta={b === payoff ? delta : ''} />
            : <EscalationScene {...t} />;
          // each scene exists only during its own beat
          return (
            <Within key={i} from={Math.round(b.start * fps)} to={Math.round(b.end * fps)}>
              {scene}
            </Within>
          );
        })}
        <FinleyLayer props={props} />
        </Camera>
        <MarginRuleScene outro={outro} />
        {props.series?.part === 1 ? <NextPartCard outro={outro} text={props.series.nextPart} /> : null}
        {props.series?.part ? <PartTag part={props.series.part} /> : null}
        <Captions chunks={captions} hideFrom={Math.round(outro.start * fps)} hideBefore={hook ? Math.round(hook.end * fps) : undefined} />
      </AbsoluteFill>
    </Paper>
    <LoopPoster props={props} />
    <Audio src={staticFile(props.audio)} />
    </AbsoluteFill>
  );
};
