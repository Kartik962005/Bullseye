import type { CSSProperties } from 'react';

// One deep colour at a time: every share takes the colour of its sector.
// Each hue is an OKLCH angle and chroma; the lightness comes from the theme.

export type Hue = readonly [angle: number, chroma: number];

export const HUES = {
  blue: [264, 0.145],
  petrol: [205, 0.062],
  wine: [8, 0.115],
  forest: [158, 0.072],
  jade: [182, 0.064],
  plum: [322, 0.1],
  slate: [250, 0.052],
  ocean: [240, 0.09],
  bronze: [68, 0.068],
  olive: [118, 0.07],
  indigo: [284, 0.13],
} as const satisfies Record<string, Hue>;

export type HueName = keyof typeof HUES;

/** NSE sector names (tonight's calls) and Yahoo ones (the market table). */
const BY_SECTOR: Record<string, HueName> = {
  'Automobile and Auto Components': 'slate',
  'Capital Goods': 'ocean',
  Chemicals: 'petrol',
  Construction: 'wine',
  'Construction Materials': 'bronze',
  'Consumer Durables': 'plum',
  'Consumer Services': 'blue',
  'Fast Moving Consumer Goods': 'forest',
  'Financial Services': 'ocean',
  Healthcare: 'jade',
  'Information Technology': 'indigo',
  'Metals & Mining': 'slate',
  'Oil Gas & Consumable Fuels': 'olive',
  Power: 'plum',
  Realty: 'wine',
  Services: 'ocean',
  Telecommunication: 'indigo',
  Textiles: 'plum',
  'Basic Materials': 'petrol',
  'Communication Services': 'indigo',
  'Consumer Cyclical': 'blue',
  'Consumer Defensive': 'forest',
  Energy: 'olive',
  Industrials: 'slate',
  'Real Estate': 'wine',
  Technology: 'indigo',
  Utilities: 'plum',
};

export const DEFAULT_HUE: HueName = 'blue';

export const hueForSector = (sector?: string | null): HueName => (sector && BY_SECTOR[sector]) || 'slate';

/** When two of tonight's shares come from one sector, the later one takes the next free colour. */
const SPARE: HueName[] = ['wine', 'forest', 'indigo', 'bronze', 'plum', 'jade', 'blue', 'olive', 'petrol'];

export function huesFor(sectors: Array<string | null | undefined>): HueName[] {
  const used = new Set<HueName>();
  return sectors.map(sector => {
    let hue = hueForSector(sector);
    if (used.has(hue)) hue = SPARE.find(name => !used.has(name)) ?? hue;
    used.add(hue);
    return hue;
  });
}

/** Sets the colour of an element and everything inside it. */
export const hueStyle = (name: HueName): CSSProperties =>
  ({ '--h': HUES[name][0], '--c': HUES[name][1] }) as CSSProperties;

/** The same as inline CSS text, for elements made by hand. */
export const hueCss = (name: HueName) => `--h:${HUES[name][0]};--c:${HUES[name][1]}`;

/** Sets the colour of the whole page: header, links and the closing block. */
export function paintPage(name: HueName) {
  const root = document.documentElement.style;
  root.setProperty('--h', String(HUES[name][0]));
  root.setProperty('--c', String(HUES[name][1]));
  return unpaintPage;
}
/** Whoever painted the page takes the colour along on leaving: the next page brings its own. */
export function unpaintPage() {
  document.documentElement.style.removeProperty('--h');
  document.documentElement.style.removeProperty('--c');
}
