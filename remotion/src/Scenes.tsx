import React from 'react';
import { AbsoluteFill, Img, OffthreadVideo, Sequence, interpolate, staticFile, useCurrentFrame, useVideoConfig } from 'remotion';
import { ramp, window01 } from './anim';
import { CoinPile } from './components/Coins';
import { Curves, Donut, VersusBars } from './components/Charts';
import { DigitRoll } from './components/DigitRoll';
import { Handwrite, MarkerUnderline, Sticker } from './components/Ink';
import { PixelBurst } from './components/PixelBurst';
import { C, EASE, FONT, SAFE } from './theme';
import type { Beat, ManimClip, Note, Outro, ShortProps } from './types';

/** Move a cue to the nearest speech onset (from librosa) if one is close, so things land on the voice. */
export const snapToRhythm = (t: number, rhythm: number[], within = 0.35) => {
  let best = t;
  let d = within;
  for (const r of rhythm) {
    if (Math.abs(r - t) < d) {
      d = Math.abs(r - t);
      best = r;
    }
  }
  return best;
};

const f = (s: number, fps: number) => Math.round(s * fps);

// ---------- hook + escalation: the two choices with their coin piles ----------

const CARD_W = 450;
const CARD_H = 480;
export const PILE = { w: 380, h: 250 };

export const ChoiceCards: React.FC<{
  choices: string[];
  hook: Beat;
  escalation?: Beat;
  physics: ShortProps['physics'];
}> = ({ choices, hook, escalation, physics }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const h0 = f(hook.start, fps);
  const e0 = escalation ? f(escalation.start, fps) : f(hook.end, fps);
  const end = escalation ? f(escalation.end, fps) : f(hook.end, fps);
  // in the escalation the cards shrink to the top so the story has room
  const shrink = escalation ? ramp(frame, e0, 26, EASE.inOut) : 0;
  const scale = 1 - 0.42 * shrink;
  const top = interpolate(shrink, [0, 1], [620, SAFE.top + 20]);
  const out = 1 - ramp(frame, end - 10, 10, EASE.in);
  return (
    <div style={{ position: 'absolute', left: 0, right: 0, top, display: 'flex', justifyContent: 'center', gap: 40 * scale, opacity: out }}>
      {choices.slice(0, 2).map((label, i) => {
        // fully on screen from frame 0: the first frame is the poster and the loop point
        const p = 1 + 0 * h0;
        const pile = physics?.cards[i];
        return (
          <div
            key={i}
            style={{
              position: 'relative',
              width: CARD_W * scale,
              height: CARD_H * scale,
              opacity: p,
              translate: `0px ${(1 - p) * 80}px`,
            }}
          >
            <div
              style={{
                position: 'absolute',
                left: 0,
                top: 0,
                width: CARD_W,
                height: CARD_H,
                scale: String(scale),
                transformOrigin: '0 0',
                background: C.card,
                border: `6px solid ${i === 0 ? C.blue : C.red}`,
                borderRadius: 28,
                boxShadow: `0 14px 0 ${C.shadow}`,
                rotate: `${i === 0 ? -1.2 : 1.2}deg`,
                overflow: 'hidden',
              }}
            >
              <div
                style={{
                  fontFamily: FONT.sans,
                  fontWeight: 700,
                  fontSize: 58,
                  color: i === 0 ? C.blue : C.red,
                  textAlign: 'center',
                  padding: '30px 20px 0',
                  lineHeight: 1.1,
                }}
              >
                {label}
              </div>
              <div style={{ position: 'absolute', left: (CARD_W - PILE.w) / 2, bottom: 26, width: PILE.w, height: PILE.h }}>
                {pile ? <CoinPile tracks={pile.coins} startFrame={pile.startFrame} /> : null}
              </div>
            </div>
          </div>
        );
      })}
    </div>
  );
};

// Money figures in a line: "$3,000", "₹1.2 lakh", "8%", "380,000".
const FIGURE = /([$€£₹]\s?\d[\d,]*(?:\.\d+)?(?:\s?(?:k|K|M|million|billion|lakh|crore))?|\d[\d,]*(?:\.\d+)?\s?%|\d{1,3}(?:,\d{3})+)/g;

const figureValue = (s: string) => {
  const n = Number(s.replace(/[^\d.]/g, ''));
  const mult = /million|M\b/.test(s) ? 1e6 : /billion/.test(s) ? 1e9 : /crore/.test(s) ? 1e7 : /lakh/.test(s) ? 1e5 : /k\b|K\b/.test(s) ? 1e3 : 1;
  return Number.isFinite(n) ? n * mult : 0;
};

/** The biggest money figure in the hook (or else the title), for the cold open's hero number. */
export const heroFigure = (hook: string, title: string) => {
  for (const src of [hook, title]) {
    const money = (src.match(FIGURE) ?? []).filter((m) => /[$€£₹]/.test(m));
    if (money.length) return money.sort((a, b) => figureValue(b) - figureValue(a))[0].replace(/\s+/g, ' ').trim();
  }
  return '';
};

/** Bold printed line with every money figure in red on a yellow marker. */
const Headline: React.FC<{ text: string; size: number }> = ({ text, size }) => {
  const parts = text.split(FIGURE);
  return (
    <div style={{ fontFamily: FONT.sans, fontWeight: 700, fontSize: size, color: C.ink, lineHeight: 1.08, letterSpacing: -0.5 }}>
      {parts.map((part, i) =>
        i % 2 === 1 ? (
          <span
            key={i}
            style={{
              color: C.red,
              background: `linear-gradient(transparent 58%, ${C.hilite} 58%, ${C.hilite} 92%, transparent 92%)`,
              padding: '0 4px',
              whiteSpace: 'nowrap',
            }}
          >
            {part}
          </span>
        ) : (
          <React.Fragment key={i}>{part}</React.Fragment>
        ),
      )}
    </div>
  );
};

const headlineSize = (n: number) => (n <= 28 ? 104 : n <= 48 ? 92 : n <= 64 ? 82 : n <= 80 ? 74 : 66);

export const HookScene: React.FC<{ beat: Beat; title?: string; coldOpen?: boolean }> = ({ beat, title = '', coldOpen = true }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const s = f(beat.start, fps);
  const e = f(beat.end, fps);
  const fade = 1 - ramp(frame, e - 8, 8, EASE.in);
  const q = beat.spoken.trim();
  if (!coldOpen) {
    return (
      <AbsoluteFill style={{ opacity: fade }}>
        <div style={{ position: 'absolute', left: 60, right: 60, top: SAFE.top + 10, textAlign: 'center', lineHeight: 1.12 }}>
          <Handwrite text={q} from={s - 100 * fps} fps={fps} cps={34} style={{ fontSize: q.length > 40 ? 84 : 100 }} />
        </div>
        {beat.badge ? (
          <div style={{ position: 'absolute', left: 0, right: 0, top: 1210, display: 'flex', justifyContent: 'center' }}>
            <Sticker text={beat.badge} from={Math.max(s + 20, e - Math.round(1.1 * fps))} size={50} />
          </div>
        ) : null}
      </AbsoluteFill>
    );
  }
  // Cold open: frame 0 is the thumbnail in the feed and the loop point, so everything is already
  // on screen: the spoken question in bold print, and (when there are no choice cards) the
  // biggest money figure, huge, in the empty middle of the frame.
  const hero = beat.choices.length >= 2 ? '' : heroFigure(q, title);
  const heroSize = hero.length <= 5 ? 270 : hero.length <= 8 ? 230 : hero.length <= 11 ? 180 : 140;
  // a small breath on the hero number while the voice asks the question
  const pulse = 1 + 0.03 * Math.sin(Math.max(0, frame - s) / fps * Math.PI * 1.2) * (1 - ramp(frame, e - 20, 20));
  return (
    <AbsoluteFill style={{ opacity: fade }}>
      <div style={{ position: 'absolute', left: 54, right: 54, top: SAFE.top + 6, textAlign: 'center' }}>
        <Headline text={q} size={headlineSize(q.length)} />
      </div>
      {hero ? (
        <div style={{ position: 'absolute', left: 0, right: 0, top: 690, display: 'flex', flexDirection: 'column', alignItems: 'center' }}>
          <div
            style={{
              fontFamily: FONT.sans,
              fontWeight: 700,
              fontSize: heroSize,
              color: C.red,
              lineHeight: 1,
              rotate: '-2deg',
              scale: String(pulse),
              whiteSpace: 'nowrap',
              textShadow: `0 12px 0 ${C.shadow}`,
            }}
          >
            {hero}
          </div>
          <MarkerUnderline width={Math.min(900, hero.length * heroSize * 0.56)} from={s - 100 * fps} color={C.hilite} thick={22} seed="hero" style={{ marginTop: 10 }} />
        </div>
      ) : null}
      {beat.badge ? (
        <div style={{ position: 'absolute', left: 0, right: 0, top: 1210, display: 'flex', justifyContent: 'center' }}>
          <Sticker text={beat.badge} from={Math.max(s + 20, e - Math.round(1.1 * fps))} size={50} />
        </div>
      ) : null}
    </AbsoluteFill>
  );
};

// ---------- notes: number-bearing lines written in the margin as they are spoken ----------

export const NotesStack: React.FC<{ notes: Note[]; until: number; left: number; width: number; top: number }> = ({
  notes,
  until,
  left,
  width,
  top,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const t = frame / fps;
  const shown = notes.filter((n) => n.start <= t).slice(-3);
  const out = 1 - ramp(frame, until - 10, 10, EASE.in);
  return (
    <div style={{ position: 'absolute', left, width, top, opacity: out }}>
      {shown.map((n, i) => {
        const at = f(n.start, fps);
        const p = ramp(frame, at, 16, EASE.out);
        const age = shown.length - 1 - i;
        return (
          <div
            key={`${n.start}`}
            style={{
              marginBottom: 22,
              padding: '18px 26px',
              background: age === 0 ? C.card : 'rgba(255,255,255,0.7)',
              border: `5px solid ${age === 0 ? C.ink : 'rgba(27,28,32,0.25)'}`,
              borderRadius: 22,
              boxShadow: age === 0 ? `0 10px 0 ${C.shadow}` : 'none',
              rotate: `${(i % 2 ? 1 : -1) * 1.1}deg`,
              opacity: p * (age === 0 ? 1 : 0.75),
              translate: `${(1 - p) * 70}px 0px`,
            }}
          >
            <Handwrite text={n.text} from={at} fps={fps} cps={30} style={{ fontSize: 58, lineHeight: 1.15 }} />
          </div>
        );
      })}
    </div>
  );
};

export const EscalationScene: React.FC<{ beat: Beat }> = ({ beat }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const s = f(beat.start, fps);
  const e = f(beat.end, fps);
  return (
    <AbsoluteFill style={{ opacity: 1 - ramp(frame, e - 8, 8, EASE.in) }}>
      {beat.badge ? (
        <div style={{ position: 'absolute', left: 420, top: 560 }}>
          <Sticker text={beat.badge} from={s + 30} bg={C.hilite} color={C.ink} rotate={-2} size={50} />
        </div>
      ) : null}
      <NotesStack notes={beat.notes} until={e} left={440} width={600} top={720} />
    </AbsoluteFill>
  );
};

export const PauseScene: React.FC<{ beat: Beat }> = ({ beat }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const s = f(beat.start, fps);
  const p = ramp(frame, s, 10, EASE.snap);
  return (
    <div
      style={{
        position: 'absolute',
        left: 560,
        top: 640,
        width: 260,
        height: 220,
        borderRadius: '50%',
        background: C.card,
        border: `6px solid ${C.ink}`,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        fontFamily: FONT.hand,
        fontWeight: 700,
        fontSize: 150,
        color: C.red,
        scale: String(0.6 + 0.4 * p),
        opacity: p,
      }}
    >
      ?
    </div>
  );
};

// ---------- revelation: the maths ----------

const Equations: React.FC<{ beat: Beat; from: number; clip?: ManimClip; width: number }> = ({ beat, from, clip, width }) => {
  const { fps } = useVideoConfig();
  const chart = beat.chart!;
  if (clip) {
    const h = (clip.height / clip.width) * width;
    return (
      <div style={{ position: 'relative', width, height: h }}>
        <SequenceVideo clip={clip} from={from} width={width} height={h} />
      </div>
    );
  }
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
      {chart.equations.map((eq, i) => {
        const at = from + i * Math.round(1.4 * fps);
        const res = chart.rows[i]?.value;
        return (
          <div key={i} style={{ fontSize: 56, lineHeight: 1.2, whiteSpace: 'nowrap' }}>
            <Handwrite text={eq} from={at} fps={fps} cps={16} style={{ color: C.blue }} />
            {res ? <Handwrite text={` = ${res}`} from={at + Math.round((eq.length / 16) * fps) + 4} fps={fps} cps={10} style={{ color: C.red }} /> : null}
          </div>
        );
      })}
    </div>
  );
};

const SequenceVideo: React.FC<{ clip: ManimClip; from: number; width: number; height: number }> = ({ clip, from, width, height }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const len = Math.floor(clip.durationSec * fps) - 1;
  if (frame < from) return null;
  const box: React.CSSProperties = { width, height, position: 'absolute', left: 0, top: 0 };
  // play the Manim clip once, then hold its last frame
  if (frame >= from + len) return <Img src={staticFile(clip.still)} style={box} />;
  return (
    <Sequence from={from} durationInFrames={len} layout="none">
      <OffthreadVideo src={staticFile(clip.src)} transparent muted style={box} />
    </Sequence>
  );
};

export const RevelationScene: React.FC<{ beat: Beat; manim: Record<string, ManimClip> }> = ({ beat, manim }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const chart = beat.chart;
  const s = f(beat.start, fps);
  const e = f(beat.end, fps);
  if (!chart) return null;
  const left = chart.side === 'left' ? 60 : 400;
  const width = 620;
  const D = beat.end - beat.start;
  const eqFrom = s + Math.round(0.6 * fps);
  const n = chart.rows.length;
  const cues = chart.rows.map((_, i) => f(snapToRhythm(beat.start + D * (0.5 + (0.26 / Math.max(1, n - 1)) * i), beat.rhythm), fps));
  const circleAt = f(snapToRhythm(beat.start + D * 0.82, beat.rhythm), fps);
  const title = chart.title;
  const titleP = ramp(frame, s, 14);
  return (
    <AbsoluteFill style={{ opacity: 1 - ramp(frame, e - 8, 8, EASE.in) }}>
      <div style={{ position: 'absolute', left: 60, right: 60, top: SAFE.top, textAlign: 'center', opacity: titleP }}>
        <Handwrite text={title} from={s} fps={fps} cps={22} style={{ fontSize: 92 }} />
        <div style={{ display: 'flex', justifyContent: 'center', marginTop: -6 }}>
          <MarkerUnderline width={Math.min(900, title.length * 40)} from={s + Math.round((title.length / 22) * fps)} seed="title" color={C.red} />
        </div>
      </div>
      <div style={{ position: 'absolute', left, top: 470, width }}>
        <Equations beat={beat} from={eqFrom} clip={manim.equations} width={width} />
      </div>
      <div style={{ position: 'absolute', left, top: chart.chartType === 'compound_area_curve' && chart.curveA ? 760 : 790, width }}>
        {chart.chartType === 'compound_area_curve' && chart.curveA ? (
          <Curves chart={chart} from={cues[0]} width={width} height={360} />
        ) : chart.chartType === 'donut_ring_breakdown' && chart.slices?.length ? (
          <Donut chart={chart} from={cues[0]} size={380} />
        ) : (
          <VersusBars chart={chart} cues={cues} circleAt={circleAt} width={width} />
        )}
      </div>
    </AbsoluteFill>
  );
};

// ---------- payoff ----------

export const PayoffScene: React.FC<{ beat: Beat; delta: string }> = ({ beat, delta }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const s = f(beat.start, fps);
  const e = f(beat.end, fps);
  const head = beat.badge || '';
  const m = delta.match(/^([^0-9]*)([0-9][0-9,]*(?:\.[0-9]+)?)(.*)$/);
  const at = s + Math.round(0.9 * fps);
  const box = ramp(frame, at - 6, 18, EASE.out);
  return (
    <AbsoluteFill style={{ opacity: 1 - ramp(frame, e - 8, 8, EASE.in) }}>
      <div style={{ position: 'absolute', left: 60, right: 60, top: SAFE.top + 10, textAlign: 'center' }}>
        <Handwrite text={head} from={s} fps={fps} cps={20} style={{ fontSize: 104 }} />
        <div style={{ display: 'flex', justifyContent: 'center', marginTop: -10 }}>
          <MarkerUnderline width={Math.min(920, head.length * 46)} from={s + Math.round((head.length / 20) * fps)} seed="payoff" color={C.blue} />
        </div>
      </div>
      {delta ? (
        <div
          style={{
            position: 'absolute',
            left: 410,
            width: 620,
            top: 560,
            padding: '34px 30px',
            background: C.card,
            border: `6px solid ${C.red}`,
            borderRadius: 30,
            boxShadow: `0 14px 0 ${C.shadow}`,
            textAlign: 'center',
            opacity: box,
            scale: String(0.9 + 0.1 * box),
            rotate: '-1deg',
          }}
        >
          <div style={{ color: C.red, lineHeight: 1 }}>
            {m ? (
              <>
                <span style={{ fontFamily: FONT.sans, fontWeight: 700, fontSize: 120 }}>{m[1]}</span>
                <DigitRoll value={m[2]} from={at} fontSize={120} color={C.red} fontFamily={FONT.sans} len={34} />
                <div style={{ fontFamily: FONT.sans, fontWeight: 600, fontSize: 50, color: C.ink, marginTop: 14 }}>{m[3].trim()}</div>
              </>
            ) : (
              <span style={{ fontFamily: FONT.sans, fontWeight: 700, fontSize: 80 }}>{delta}</span>
            )}
          </div>
        </div>
      ) : null}
      <NotesStack notes={beat.notes.slice(-1)} until={e} left={410} width={620} top={960} />
    </AbsoluteFill>
  );
};

// ---------- outro: the Margin Rule ----------

export const MarginRuleScene: React.FC<{ outro: Outro }> = ({ outro }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const s = f(outro.start, fps);
  const stamp = ramp(frame, s, 12, EASE.snap);
  const sc = interpolate(stamp, [0, 0.7, 1], [2.2, 0.92, 1]);
  // Write the rule while it is being said: start on its first spoken word and finish just before the
  // voice does. Older props without voice timing fall back to a fixed delay after the stamp.
  const voiced = typeof outro.ruleStart === 'number' && typeof outro.ruleEnd === 'number' && outro.ruleEnd > outro.ruleStart;
  const ruleFrom = voiced ? Math.max(s + 4, f(outro.ruleStart as number, fps) - 2) : s + Math.round(0.55 * fps);
  const ruleCps = voiced
    ? Math.min(32, Math.max(10, (outro.ruleText.length * 1.12) / Math.max(0.8, (outro.ruleEnd as number) - (outro.ruleStart as number))))
    : 15;
  const ringP = ramp(frame, s + 4, 18, EASE.out);
  if (frame < s) return null;
  return (
    <AbsoluteFill>
      <div style={{ position: 'absolute', left: 0, right: 0, top: SAFE.top + 40, display: 'flex', justifyContent: 'center' }}>
        <div style={{ position: 'relative' }}>
          <div
            style={{
              position: 'absolute',
              left: '50%',
              top: '50%',
              width: 520,
              height: 520,
              marginLeft: -260,
              marginTop: -260,
              borderRadius: '50%',
              border: `8px solid ${C.red}`,
              opacity: (1 - ringP) * 0.6,
              scale: String(0.3 + ringP * 1.1),
            }}
          />
          <div
            style={{
              fontFamily: FONT.sans,
              fontWeight: 700,
              fontSize: 104,
              color: C.red,
              border: `10px solid ${C.red}`,
              borderRadius: 26,
              padding: '6px 40px',
              rotate: '-4deg',
              scale: String(sc),
              opacity: frame < s ? 0 : Math.min(1, stamp * 3),
              background: 'rgba(255,255,255,0.85)',
              letterSpacing: '0.02em',
            }}
          >
            MARGIN RULE
          </div>
          <div style={{ position: 'absolute', left: '12%', top: '20%' }}>
            <PixelBurst fx="collectBurst" from={s + 8} x={0} y={0} pixel={7} seed={4} />
          </div>
          <div style={{ position: 'absolute', left: '88%', top: '80%' }}>
            <PixelBurst fx="collectBurst" from={s + 12} x={0} y={0} pixel={7} seed={9} />
          </div>
        </div>
      </div>
      <div
        style={{
          position: 'absolute',
          left: 90,
          right: 90,
          top: 620,
          textAlign: 'center',
          lineHeight: 1.16,
        }}
      >
        <Handwrite text={outro.ruleText} from={ruleFrom} fps={fps} cps={ruleCps} style={{ fontSize: 86 }} />
      </div>
      {outro.loopText ? (
        <div
          style={{
            position: 'absolute',
            left: 0,
            right: 0,
            top: SAFE.captionY - 40,
            textAlign: 'center',
            fontFamily: FONT.sans,
            fontWeight: 600,
            fontSize: 56,
            color: C.inkSoft,
            opacity: window01(frame, f(outro.end, fps) - Math.round(1.6 * fps), f(outro.end, fps) + 30, 10, 1),
          }}
        >
          {outro.loopText}…
        </div>
      ) : null}
    </AbsoluteFill>
  );
};
