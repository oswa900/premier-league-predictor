// Datos de la API local. Deben coincidir con src/plp/api/service.py.

export type Triple = [number, number, number];
export type MarketKey = "h2h" | "totals" | "spreads";

export interface Team { id: string; name: string; abbr: string }

export interface Price { book: string; odds: number; updated: string; received: string }

export interface Option {
  key: string;
  market: MarketKey | "double_chance" | "both_score";
  selection: string;
  line: number | null;
  won: number;
  returned: number;
  lost: number;
  /** Con devoluciones, es la parte ganada entre la ganada y la perdida. */
  probability: number;
  low: number;
  high: number;
  fair_odds: number;
  minimum_odds: number;
  price: Price | null;
  value: number | null;
  simulated: boolean;
}

export interface Prediction {
  model: string;
  version: string;
  cutoff: string;
  level: number;
  outcomes: Triple;
  frequency: Triple;
  expected_goals: [number, number];
  scores: number[][];
  best_score: { home: number; away: number; probability: number };
  options: Option[];
  factors: { id: "strength" | "home"; change: number }[];
}

export interface MarketView { line: number | null; probabilities: number[]; books: number; oldest: string }
export type MarketViews = Record<MarketKey, MarketView | null>;

export interface Market { id: MarketKey; name: string; state: "none"; reason: string }

export interface MatchInfo {
  id: string; home: Team; away: Team; day: string; kickoff: string; status: string;
  decision: string; cutoff: string; state: "preview" | "saved" | "missing";
  saved_at: string | null; problems: string[];
}

export interface BriefMatch extends MatchInfo { outcomes: Triple | null; over25: number | null }

export interface CaptureNotes {
  last: string | null;
  total_problems: number;
  problems: { target: string; purpose: string; reason: string; missed: boolean }[];
}

export interface Home {
  now: string;
  next_decision: { at: string; day: string; matches: number } | null;
  days: { day: string; decision: string; matches: BriefMatch[] }[];
  markets: Market[];
  captures: CaptureNotes;
  attribution: string;
  updated: string;
}

export interface Recent {
  day: string; home: Team; away: Team; score: [number, number]; result: "won" | "drawn" | "lost";
}

export interface CaptureView {
  received: string;
  purpose: "decision" | "reference";
  market: MarketViews;
  book: string;
  quotes: { market: MarketKey; line: number | null; prices: number[]; updated: string }[];
}

export interface MatchDetail extends MatchInfo {
  prediction: Prediction | null;
  market: MarketViews | null;
  captures: CaptureView[];
  recent: { home: Recent[]; away: Recent[] };
  markets: Market[];
  attribution: string;
  updated: string;
}

export interface CalendarMatch {
  id: string; home: Team; away: Team; day: string; kickoff: string; status: string; score: [number, number] | null;
}
export interface Calendar { season: string; matches: CalendarMatch[] }

export interface ForecastRow {
  id: string; home: Team; away: Team; day: string; kickoff: string;
  state: "preview" | "saved"; complete: boolean; option: Option;
}
export interface Forecasts { items: ForecastRow[]; markets: Market[]; min_value: number }

export interface TableRow {
  position: number; team: Team; played: number; won: number; drawn: number; lost: number;
  for: number; against: number; difference: number; deducted: number; points: number;
}
export interface Standings {
  season: string; rows: TableRow[]; unconfirmed: number; updated: string;
  deductions: { team: Team; points: number; day: string; source: string }[];
}

export interface Strength { attack: number; defense: number }
export interface Teams {
  items: (Team & { position: number; points: number; played: number; strength: Strength | null })[];
  model: { configuration: string; cutoff: string };
}
export interface TeamDetail {
  team: Team; table: TableRow; recent: Recent[]; next: CalendarMatch[]; strength: Strength | null;
}

export interface Simulation { home: Team; away: Team; prediction: Prediction }

export interface HistoryItem {
  fixture: string; day: string; home: Team; away: Team; decision: string; saved: string;
  status: "pending" | "closed" | "missed" | "withdrawn";
  score: [number, number] | null; corrected: boolean; hit: boolean | null; outcomes: Triple | null;
  model: string | null; priced: boolean; reason: string | null; problems: string[];
}
export interface CaptureItem {
  at: string; target: string; purpose: "decision" | "reference" | "test";
  status: "captured" | "failed" | "missed"; reason: string | null; cost: number | null;
}
export interface History {
  items: HistoryItem[];
  counts: Record<HistoryItem["status"], number>;
  evaluable: number;
  hits: { hit: number; total: number };
  captures: CaptureItem[];
  capture_counts: Record<CaptureItem["status"], number>;
}

export interface Metrics { log_loss: number; rps: number; brier: number; accuracy: number; ece: number }
export interface Difference { mean: number; interval_dates: [number, number]; interval_weeks: [number, number] }
export type ModelKey = "selected" | "elo" | "frequency";
export interface Performance {
  available: true;
  matches: { total: number; first_day: string; last_day: string; by_season: Record<string, number> };
  hypothesis: { text: string; alpha: number; upper_bound: number; eligible: boolean; passed: boolean };
  comparisons: Record<"selected_vs_elo" | "selected_vs_frequency" | "elo_vs_frequency", Difference>;
  models: Record<ModelKey, Metrics & {
    configuration: string; uncalibrated_log_loss: number;
    by_season: Record<string, { log_loss: number; matches: number }>;
  }>;
  families: Record<string, Metrics & { selectable: boolean; without_pandemic: number }>;
  selected_family: string;
  steps: {
    challenger: string; incumbent: string; difference: number; seasons_better: number;
    upper_bound: number; accepted: boolean;
  }[];
  outer_matches: number;
  configurations: number;
  market_comparison: string;
  goals: Record<string, Record<string, { log_loss: number }>>;
  commit: string;
}

export interface Step { at: string; ok: boolean; error: string | null; last_ok: string | null }
export interface Status {
  model:
    | { ok: true; configuration: string; version: string; cutoff: string; current: boolean; pinned: boolean }
    | { ok: false; error: string };
  data_version: string;
  history: { version: string; counts: { dev: number; sealed: number }; totals: { rejected: number; conflicts: number } };
  season: {
    label: string; results: number; fixtures: number;
    pending: { home: Team; away: Team; day: string; reason: string }[];
  };
  sources: Record<string, { fetched_at: string; revision: string | null }>;
  automation: {
    last: string | null; steps: Record<string, Step>;
    next_capture: { purpose: string; start: string; end: string } | null;
  };
  credits: {
    month: string; spent: number; project_limit: number; account_limit: number;
    by_purpose: Record<string, number>;
    account: { used: number; remaining: number; seen_at: string } | null;
  };
  captures: CaptureNotes;
}

export interface UpdateStatus { running: boolean; error: string | null; wait_seconds: number }

/** Error con un mensaje que se puede mostrar. */
export class ApiError extends Error {
  constructor(message: string, readonly status = 0) { super(message); }
}

async function request<T>(path: string, init: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, init);
  } catch (e) {
    if (init.signal?.aborted) throw e;
    throw new ApiError("No se pudo conectar con Víspera. Comprueba que siga abierta en la consola.");
  }
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok || body === null) {
    const message = (body as { error?: unknown } | null)?.error;
    throw new ApiError(
      typeof message === "string" ? message : `Víspera respondió con el error ${response.status}.`, response.status);
  }
  return body as T;
}

export const load = <T>(path: string, signal?: AbortSignal) =>
  request<T>(path, { signal: signal ?? null, headers: { Accept: "application/json" } });

let token: string | null = null;

/** Envía una acción. Si Víspera se reinició, pide un token nuevo y lo intenta una vez más. */
export async function send<T>(path: string, body: object, retry = true): Promise<T> {
  token ??= (await load<{ token: string }>("/api/session")).token;
  try {
    return await request<T>(path, {
      method: "POST", body: JSON.stringify(body),
      headers: { "Content-Type": "application/json", "X-Vispera-Token": token },
    });
  } catch (e) {
    if (retry && e instanceof ApiError && e.status === 403) {
      token = null;
      return send<T>(path, body, false);
    }
    throw e;
  }
}
