import type { ScreenMetricRow, SumTable } from '@/app/screens/screen-data';

/** What a tested rule says about itself. */
export type RuleSaid = {
  /** The rule as one sentence. */
  rule?: string | null;
  /** True when the question gave no way out and one was added. */
  assumed_exit?: boolean;
  /** When its trades are made and what they cost, in words. */
  how?: string;
  from?: string | null;
  to?: string | null;
};

export type Trade = {
  buy_date: string;
  buy_price: number;
  holding_days: number;
  return_pct: number;
  sell_date?: string;
  sell_price?: number;
  /** Of a trade that is still open. */
  current_price?: number;
};

export type Backtest = RuleSaid & {
  /** The company's name. */
  name?: string;
  summary?: {
    total_trades: number;
    wins: number;
    win_rate: number;
    total_return_pct: number;
    avg_return_per_trade_pct: number;
    max_drawdown_pct?: number;
  } | null;
  trades?: Trade[];
  open_trade?: Trade | null;
  current_signal?: string;
  buy_and_hold_return_pct?: number;
};

export type ScanRow = {
  ticker: string;
  symbol?: string;
  name?: string;
  total_trades: number;
  wins?: number;
  win_rate: number;
  total_return_pct: number;
  buy_hold_pct: number;
};

export type Scan = RuleSaid & {
  /** Which shares: "the 150 largest NSE companies". */
  shares?: string;
  scanned: number;
  universe?: number;
  partial?: boolean;
  traded: number;
  profitable: number;
  beat_buy_hold: number;
  avg_total_return_pct: number;
  avg_buy_hold_pct?: number;
  total_trades?: number;
  win_rate?: number;
  /** The best ones first. */
  rows: ScanRow[];
};

export type MoversScan = {
  session_date: string | null;
  window?: 'day' | 'week' | 'month';
  direction: string;
  coverage: number;
  universe: number;
  ready: boolean;
  rows: Array<{ ticker: string; symbol?: string; name?: string; date: string; close: number; change_pct: number }>;
};

/** Shares that fit a question, the first of them as rows, or a table such as an average for each sector. */
export type ScreenerResult = {
  rows: ScreenMetricRow[];
  count?: number;
  more?: boolean;
  columns?: string[];
  table?: SumTable | null;
  sql?: string | null;
  explanation?: string;
};

export type AskAiResponse = {
  answer: string;
  mode: string;
  success?: boolean;
  model_used: string;
  target_stock: string | null;
  backtest: Backtest | null;
  scan: Scan | MoversScan | null;
  screener?: ScreenerResult | null;
  suggestions?: string[];
  conversation_id?: string;
  saved?: boolean;
  strategy_json?: Record<string, unknown> | null;
  strategy_alert?: {
    alertable?: boolean;
    quality?: { alertable?: boolean; reason?: string };
    rule?: string | null;
    disclaimer?: string;
  };
  disclaimer?: string;
};

export type ChatMessage = {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  data?: Partial<AskAiResponse>;
  error?: boolean;
  thoughtMs?: number;
  /** The question an error belongs to, so it can be retried. */
  retryPrompt?: string;
};

export type ConversationSummary = {
  id: string;
  title: string;
  updated_at: string;
};
