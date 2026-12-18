// The two-paths Short: two people start with the same budget and walk their own lane.
// Every price card they walk into is a choice the voice names; Finley comments from the middle and picks a lane.
import React, { useMemo } from 'react';
import { Audio } from '@remotion/media';
import { AbsoluteFill, Freeze, interpolate, staticFile, useCurrentFrame, useVideoConfig } from 'remotion';
import { ramp, window01 } from '../anim';
import { Captions } from '../components/Captions';
import { DigitRoll } from '../components/DigitRoll';
import { Finley, levelAt } from '../components/Finley';
import { Handwrite, Paper, Sticker } from '../components/Ink';
import { PixelBurst } from '../components/PixelBurst';
import { MarginRuleScene } from '../Scenes';
import { C, EASE, FONT } from '../theme';
import type { ShortProps, TwoPaths } from '../types';
import { Hud } from './Hud';
import { Walker, LOOKS } from './Walker';
import { Ground, PriceCard, PropsLayer, roadside } from './World';
import {
  ACCENT,
  GAIN,
  HIT_Z,
  LOSS,
  RUN_SPEED,
  WALKER_Z,
  distanceTable,
  events,
  laneX,
  money,
  phases,
  project,
  speedAt,
  type Phases,
} from './world';

const f = (s: number, fps: number) => Math.round(s * fps);
const clampX = (x: number, half: number) => Math.max(20 + half, Math.min(1060 - half, x));
const WALKER_FEET = project(0, 0, WALKER_Z).sy;
const WALKER_H = 1.7 * project(0, 0, WALKER_Z).k;
const walkerX = (i: number) => project(laneX(i), 0, WALKER_Z).sx;

/** The road, its props, the cards and both walkers at one moment. */
const RoadScene: React.FC<{ tp: TwoPaths; ph: Phases; dist: Float64Array }> = ({ tp, ph, dist }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const t = frame / fps;
  const d = dist[Math.min(frame, dist.length - 1)];
  const evs = useMemo(() => events(tp), [tp]);
  const payoffFrom = ph.payoff ? f(ph.payoff.start, fps) : 1e9;
  const pickP = ramp(frame, payoffFrom, 18, EASE.out);
  const glow = [0, 1].map((i) => (i === tp.pick ? pickP : 0));
  const dim = [0, 1].map((i) => (i === tp.pick ? 0 : pickP));
  const props = roadside(d);
  const cards = evs
    .map((ev) => ({ ev, z: dist[Math.min(f(ev.at, fps), dist.length - 1)] + HIT_Z - d }))
    .sort((a, b) => b.z - a.z);
  const stride = Math.min(1, (speedAt(t, ph) / RUN_SPEED) * 1.7);
  return (
    <AbsoluteFill>
      <Ground distance={d} dim={dim} glow={glow} />
      <PropsLayer props={props.filter((p) => p.z >= WALKER_Z)} />
      {cards.map(({ ev, z }, i) => (
        <PriceCard key={i} ev={ev} z={z} currency={tp.currency} />
      ))}
      {[0, 1].map((i) => (
        <Walker
          key={i}
          x={walkerX(i)}
          y={WALKER_FEET}
          height={WALKER_H}
          look={LOOKS[i]}
          phase={(d / 1.25) * Math.PI * 2 + i * 0.9}
          stride={stride}
          breathe={Math.sin(t * 2.6 + i)}
          opacity={1 - 0.45 * dim[i]}
        />
      ))}
      <PropsLayer props={props.filter((p) => p.z < WALKER_Z)} />
    </AbsoluteFill>
  );
};

/** What each person just paid for, popping up over their head, with a coin burst. */
const Hits: React.FC<{ tp: TwoPaths }> = ({ tp }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const evs = useMemo(() => events(tp), [tp]);
  return (
    <>
      {evs.map((ev, i) => {
        const at = f(ev.at, fps);
        const next = evs.find((e) => e.path === ev.path && e.at > ev.at);
        const until = Math.min(at + f(2.0, fps), next ? f(next.at, fps) : Infinity);
        if (frame < at - 2 || frame >= until + 2) return null;
        const op = window01(frame, at, until, 6, 8);
        const pop = ramp(frame, at, 10, EASE.snap);
        const rise = ramp(frame, at, f(2, fps), EASE.out);
        const loss = ev.amount < 0;
        const x = clampX(walkerX(ev.path), 230);
        return (
          <React.Fragment key={i}>
            <PixelBurst
              fx="collectBurst"
              from={at}
              x={walkerX(ev.path)}
              y={WALKER_FEET - WALKER_H * 0.3}
              pixel={6}
              seed={5 + i}
            />
            <div
              style={{
                position: 'absolute',
                left: x - 230,
                width: 460,
                top: 566 - rise * 24,
                opacity: op,
                scale: String(interpolate(pop, [0, 0.7, 1], [0.6, 1.08, 1])),
                display: 'flex',
                flexDirection: 'column',
                alignItems: 'center',
                textAlign: 'center',
              }}
            >
              <div
                style={{
                  fontFamily: FONT.sans,
                  fontWeight: 600,
                  fontSize: 38,
                  color: C.ink,
                  background: 'rgba(255,255,255,0.92)',
                  borderRadius: 16,
                  padding: '4px 16px',
                  lineHeight: 1.1,
                }}
              >
                {ev.label}
              </div>
              <div
                style={{
                  fontFamily: FONT.sans,
                  fontWeight: 700,
                  fontSize: 76,
                  color: loss ? LOSS : GAIN,
                  WebkitTextStroke: '3px #fff',
                  paintOrder: 'stroke',
                  lineHeight: 1.05,
                }}
              >
                {money(ev.amount, tp.currency, true)}
              </div>
            </div>

          </React.Fragment>
        );
      })}
    </>
  );
};

const HookTitle: React.FC<{ tp: TwoPaths; ph: Phases }> = ({ tp, ph }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  if (!ph.hook) return null;
  const from = f(ph.hook.start + 0.15, fps);
  const to = f((ph.escalation?.start ?? ph.hook.end) + 0.2, fps);
  if (frame >= to + 12) return null;
  const go = ph.escalation ? f(ph.escalation.start, fps) : -1;
  return (
    <>
      <div style={{ position: 'absolute', left: 60, right: 60, top: 590, textAlign: 'center', opacity: window01(frame, from, to, 8, 12) }}>
        <Handwrite text={`Same ${money(tp.budget, tp.currency)}. Two choices.`} from={from} fps={fps} cps={22} style={{ fontSize: 76 }} />
      </div>
      {go >= 0 && frame >= go && frame < go + f(0.9, fps) ? (
        <div style={{ position: 'absolute', left: 0, right: 0, top: 720, textAlign: 'center' }}>
          <Sticker text="GO!" from={go} bg={GAIN} size={86} rotate={-5} />
        </div>
      ) : null}
    </>
  );
};

const PauseTitle: React.FC<{ tp: TwoPaths; ph: Phases }> = ({ ph }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  if (!ph.pause) return null;
  const from = f(ph.pause.start + 0.1, fps);
  const to = f(ph.pause.end, fps);
  if (frame < from || frame >= to) return null;
  return (
    <div style={{ position: 'absolute', left: 60, right: 60, top: 600, textAlign: 'center', opacity: window01(frame, from, to, 6, 8) }}>
      <Handwrite text="Who's ahead?" from={from} fps={fps} cps={40} style={{ fontSize: 92, color: C.blue }} />
    </div>
  );
};

/** The final comparison: both totals as bars, then the gap. Replaces the score cards for the revelation. */
const Scoreboard: React.FC<{ tp: TwoPaths; ph: Phases }> = ({ tp, ph }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  if (!ph.revelation) return null;
  const from = f(ph.revelation.start, fps);
  const to = f(ph.payoff?.start ?? ph.outroStart, fps);
  if (frame < from || frame >= to) return null;
  const enter = ramp(frame, from, 14, EASE.snap);
  const top = Math.max(...tp.paths.map((p) => p.end), 1);
  const winner = tp.paths[0].end >= tp.paths[1].end ? 0 : 1;
  const gapFrom = from + f(1.3, fps);
  return (
    <div style={{ position: 'absolute', left: 45, top: 250, width: 990, opacity: window01(frame, from, to, 8, 8) }}>
      <div
        style={{
          background: '#FFFFFF',
          border: `7px solid #1C1B19`,
          borderRadius: 30,
          boxShadow: `0 12px 0 ${C.gold}`,
          padding: '22px 30px 26px',
          scale: String(interpolate(enter, [0, 1], [0.9, 1])),
        }}
      >
        <div style={{ fontFamily: FONT.hand, fontSize: 48, color: C.inkSoft, marginBottom: 10 }}>
          {tp.period ? `After ${tp.period}` : 'Money left'}
        </div>
        {tp.paths.map((p, i) => {
          const grow = ramp(frame, from + 6 + i * 8, 26, EASE.out);
          const w = Math.max(0.03, Math.max(0, p.end) / top) * 560 * grow;
          return (
            <div key={i} style={{ display: 'flex', alignItems: 'center', height: 96, gap: 18 }}>
              <div style={{ width: 150, fontFamily: FONT.sans, fontWeight: 700, fontSize: 44, color: ACCENT[i] }}>{p.name}</div>
              <div style={{ width: w, height: 60, borderRadius: 14, background: ACCENT[i], border: '5px solid #1C1B19' }} />
              <DigitRoll value={money(p.end, tp.currency)} from={from + 6 + i * 8} fontSize={62} color={p.end < 0 ? LOSS : C.ink} fontFamily={FONT.sans} />
            </div>
          );
        })}
      </div>
      <div style={{ textAlign: 'center', marginTop: 16 }}>
        {frame >= gapFrom ? (
          <Sticker
            text={`${tp.paths[winner].name} keeps ${money(tp.gap, tp.currency)} more`}
            from={gapFrom}
            bg={C.hilite}
            color={C.ink}
            size={58}
            rotate={-3}
          />
        ) : null}
      </div>
    </div>
  );
};

/** Finley's pick: a ribbon on the chosen person's score card and the reason under the cards. */
const PickBanner: React.FC<{ tp: TwoPaths; ph: Phases }> = ({ tp, ph }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  if (!ph.payoff) return null;
  const from = f(ph.payoff.start + 0.1, fps);
  const to = f(ph.outroStart, fps);
  if (frame < from || frame >= to) return null;
  const why = ramp(frame, from + 10, 12, EASE.out);
  const op = window01(frame, from, to, 4, 8);
  const cardLeft = tp.pick === 0 ? 45 : 565;
  return (
    <>
      <div style={{ position: 'absolute', left: cardLeft, width: 470, top: 532, textAlign: 'center', opacity: op }}>
        <Sticker text="Finley's pick" from={from} bg={C.gold} color={C.ink} size={48} rotate={-3} />
      </div>
      {tp.pickReason ? (
        <div
          style={{
            position: 'absolute',
            left: 40,
            right: 40,
            top: 1440,
            textAlign: 'center',
            opacity: op * why,
            translate: `0px ${(1 - why) * 12}px`,
          }}
        >
          <span
            style={{
              fontFamily: FONT.hand,
              fontSize: 40,
              color: C.ink,
              background: 'rgba(255,255,255,0.94)',
              borderRadius: 18,
              padding: '4px 20px',
            }}
          >
            {tp.pickReason}
          </span>
        </div>
      ) : null}
    </>
  );
};

const FinleyHost: React.FC<{ props: ShortProps; tp: TwoPaths; ph: Phases }> = ({ props, tp, ph }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const t = frame / fps;
  const { beats, outro, finley } = props;
  const show = ph.escalation?.start ?? ph.hook?.end ?? 0;
  if (t < show || t >= outro.start) return null;
  const idx = beats.findIndex((b) => t >= b.start && t < b.end);
  const beat = idx >= 0 ? beats[idx] : beats[beats.length - 1];
  const pickPose = tp.pick === 0 ? 'pointing_left' : 'pointing_right';
  const poseOf = (role: string, pose: string) => (role === 'payoff' && finley[pickPose] ? pickPose : pose);
  const pose = poseOf(beat.role, beat.pose);
  const prevBeat = idx > 0 ? beats[idx - 1] : undefined;
  const prev = prevBeat ? poseOf(prevBeat.role, prevBeat.pose) : undefined;
  const enter = ramp(frame, f(show, fps), 16, EASE.snap);
  const height = 470;
  const left = 540 - (height * (480 / 760)) / 2;
  const top = 1268 - height + (1 - enter) * 260;
  return (
    <Finley
      pose={pose}
      prevPose={prev}
      poseFrom={f(beat.start, fps)}
      sprites={finley}
      level={levelAt(frame, fps, beats, outro)}
      height={height}
      style={{ left, top, opacity: enter }}
    />
  );
};

const Outro: React.FC<{ props: ShortProps }> = ({ props }) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const from = f(props.outro.start, fps);
  if (frame < from - 1) return null;
  return (
    <AbsoluteFill style={{ opacity: ramp(frame, from - 1, 10, EASE.out) }}>
      <Paper durationInFrames={durationInFrames} push={0}>
        <AbsoluteFill />
      </Paper>
    </AbsoluteFill>
  );
};

const Story: React.FC<{ props: ShortProps; tp: TwoPaths }> = ({ props, tp }) => {
  const { fps, durationInFrames } = useVideoConfig();
  const frame = useCurrentFrame();
  const ph = useMemo(() => phases(props.beats, props.outro.start), [props.beats, props.outro.start]);
  const dist = useMemo(() => distanceTable(durationInFrames, fps, ph), [durationInFrames, fps, ph]);
  const evs = useMemo(() => events(tp), [tp]);
  const revFrom = ph.revelation ? f(ph.revelation.start, fps) : Infinity;
  const revTo = f(ph.payoff?.start ?? props.outro.start, fps);
  const hudHidden = frame >= revFrom && frame < revTo;
  return (
    <AbsoluteFill>
      <RoadScene tp={tp} ph={ph} dist={dist} />
      <Hits tp={tp} />
      <HookTitle tp={tp} ph={ph} />
      <PauseTitle tp={tp} ph={ph} />
      <FinleyHost props={props} tp={tp} ph={ph} />
      {hudHidden ? null : <Hud tp={tp} evs={evs} from={f(ph.hook?.start ?? 0, fps) + 4} pickFrom={ph.payoff ? f(ph.payoff.start, fps) : 1e9} />}
      <Scoreboard tp={tp} ph={ph} />
      <PickBanner tp={tp} ph={ph} />
    </AbsoluteFill>
  );
};

/** The last half second fades back to the first frame, so the Short loops without a jump. */
const LoopBack: React.FC<{ props: ShortProps; tp: TwoPaths }> = ({ props, tp }) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const len = Math.round(0.5 * fps);
  const from = durationInFrames - len;
  if (frame < from) return null;
  return (
    <AbsoluteFill style={{ opacity: ramp(frame, from, len - 1, EASE.inOut) }}>
      <Freeze frame={0}>
        <Story props={props} tp={tp} />
      </Freeze>
    </AbsoluteFill>
  );
};

export const TwoPathsShort: React.FC<ShortProps> = (props) => {
  const { fps } = useVideoConfig();
  const tp = props.twoPaths!;
  return (
    <AbsoluteFill style={{ backgroundColor: C.paper }}>
      <Story props={props} tp={tp} />
      <Outro props={props} />
      <MarginRuleScene outro={props.outro} />
      <OutroFinley props={props} />
      <Captions chunks={props.captions} hideFrom={f(props.outro.start, fps)} />
      <LoopBack props={props} tp={tp} />
      <Audio src={staticFile(props.audio)} />
    </AbsoluteFill>
  );
};

/** Finley stays on screen for the margin rule, drawn above the paper that covers the road. */
const OutroFinley: React.FC<{ props: ShortProps }> = ({ props }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const { outro, finley, beats } = props;
  if (frame < f(outro.start, fps)) return null;
  const pose = finley.confident_rule ? 'confident_rule' : 'confident';
  return (
    <Finley
      pose={pose}
      poseFrom={f(outro.start, fps)}
      sprites={finley}
      level={levelAt(frame, fps, beats, outro)}
      height={540}
      style={{ left: 40, top: 1330 - 540 }}
    />
  );
};

export const isTwoPaths = (p: ShortProps) => p.format === 'two_paths' && !!p.twoPaths && p.twoPaths.paths?.length === 2;
