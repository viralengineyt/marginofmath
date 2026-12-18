// The props the Python bridge (engine/renderer/remotion_bridge.py) writes for one Short.
// All times are seconds from the start of the video.

export type Word = { word: string; start: number; end: number };

export type CaptionChunk = {
  text: string;
  start: number;
  end: number;
  words: Word[];
  isMarginRule?: boolean;
};

export type ChartRow = { label: string; value: string; num: number | null };

export type Chart = {
  chartType: string;
  side: 'left' | 'right';
  title: string;
  equations: string[];
  rows: ChartRow[];
  curveA?: number[];
  curveB?: number[];
  slices?: { label: string; value: number; highlight?: boolean }[];
  steps?: { label: string; delta: number; kind: string }[];
  deltaCallout?: string;
};

export type Note = { start: number; text: string };

export type Beat = {
  role: 'hook' | 'escalation' | 'pause' | 'revelation' | 'payoff' | string;
  start: number;
  end: number;
  voiceStart: number;
  voiceEnd: number;
  spoken: string;
  badge: string;
  pose: string;
  choices: string[];
  chart: Chart | null;
  // speech envelope of this beat's voice, one value (0..1) per video frame from `start`
  levels: number[];
  // speech onsets and beats from librosa, seconds
  rhythm: number[];
  // number-bearing caption chunks, rewritten with digits, for the margin notes
  notes: Note[];
};

export type Outro = {
  start: number;
  end: number;
  ruleText: string;
  loopText: string;
  levels: number[];
  // When the voice says the rule (seconds, absolute). The handwriting follows the voice when present.
  ruleStart?: number;
  ruleEnd?: number;
};

export type FinleyPose = { closed: string; open: string };

export type ManimClip = { src: string; still: string; durationSec: number; width: number; height: number };

export type CoinTrack = { x: number[]; y: number[]; a: number[] };

export type Physics = { cards: { coins: CoinTrack[]; startFrame: number }[] } | null;

export type TwoPathsStep = { label: string; amount: number; at: number; text: string };

export type TwoPath = { name: string; choice: string; end: number; steps: TwoPathsStep[] };

/** The two-paths story (format "two_paths"): two people, one budget, Finley's pick. */
export type TwoPaths = {
  budget: number;
  currency: string;
  period: string;
  gap: number;
  pick: number;
  pickReason: string;
  paths: TwoPath[];
};

export type ShortProps = {
  fps: number;
  width: number;
  height: number;
  durationSec: number;
  title: string;
  audio: string;
  beats: Beat[];
  captions: CaptionChunk[];
  outro: Outro;
  finley: Record<string, FinleyPose>;
  manim: Record<string, ManimClip>;
  physics?: Physics;
  // "classic" (default) or "two_paths"; the bridge sets it from the script
  format?: string;
  twoPaths?: TwoPaths | null;
  // Retention edit switches (SHORTS_RETENTION_EDIT=0 turns both off). Missing means on.
  edit?: { camera?: boolean; coldOpen?: boolean };
  // Two-part series: Part 1 shows "Part 2 next" at the end (engine/agents/series.py).
  series?: { part: number; nextPart: string } | null;
};
