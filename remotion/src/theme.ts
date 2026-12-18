import { loadFont } from '@remotion/fonts';
import { Easing, staticFile } from 'remotion';

// "Marker on paper": warm white paper, black marker, blue for what we are given,
// red for what we are looking for. One red focus at a time.
export const C = {
  paper: '#FAF9F5',
  grid: '#ECE8DE',
  ink: '#1B1C20',
  inkSoft: '#5B5C63',
  blue: '#2456D6',
  red: '#E23B2E',
  hilite: '#FFE27A',
  card: '#FFFFFF',
  shadow: 'rgba(27,28,32,0.10)',
  gold: '#E0A938',
  goldDark: '#9E680C',
};

export const FONT = {
  hand: 'Kalam',
  sans: 'Fredoka',
};

export const fontsReady = Promise.all([
  loadFont({ family: FONT.hand, url: staticFile('fonts/kalam-latin-400-normal.woff2'), weight: '400' }),
  loadFont({ family: FONT.hand, url: staticFile('fonts/kalam-latin-700-normal.woff2'), weight: '700' }),
  loadFont({ family: FONT.sans, url: staticFile('fonts/fredoka-latin-500-normal.woff2'), weight: '500' }),
  loadFont({ family: FONT.sans, url: staticFile('fonts/fredoka-latin-600-normal.woff2'), weight: '600' }),
  loadFont({ family: FONT.sans, url: staticFile('fonts/fredoka-latin-700-normal.woff2'), weight: '700' }),
]);

// Motion grammar (after ShotCraft's aesthetic rules): things arrive fast and settle slowly,
// nothing moves linearly, and key information holds for at least a second.
export const EASE = {
  out: Easing.bezier(0.16, 1, 0.3, 1),
  inOut: Easing.bezier(0.65, 0, 0.35, 1),
  snap: Easing.bezier(0.2, 0.9, 0.1, 1),
  in: Easing.bezier(0.55, 0, 1, 0.45),
};

// Vertical safe area for Shorts: the top bar and the bottom title/buttons cover the edges.
export const SAFE = { top: 250, captionY: 1400, bottom: 1500 };
