import type { HueName } from './hues';

// What the server works out for one share's page; see lib/server/share.ts.

/** One number of a share against a group: where it stands and the middle one. */
export type Compared = { key: string; name: string; value: string; rank: number | null; middle: string | null };

export type NearShare = { sym: string; name: string; hue: HueName; price: number | null; change: number | null };

export type SharePage = {
  ticker: string;
  symbol: string;
  exchange: string;
  name: string;
  sector: string;
  hue: HueName;
  currency: '₹' | '$';
  /** Numbers of the nightly table, until the live ones arrive. */
  price: number | null;
  change: number | null;
  asOf: string | null;
  worth: string | null;
  group: { name: string; size: number; rows: Compared[] } | null;
  moves: { size: number; rows: Compared[] } | null;
  near: { title: string; shares: NearShare[] } | null;
};
