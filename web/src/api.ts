// Datos de la API local. Deben coincidir con src/plp/api/service.py.

export type Triple = [number, number, number];

export interface Team { id: string; name: string; abbr: string }

export interface Prediction {
  model: string;
  cutoff: string;
  elo: Triple;
  frequency: Triple;
  ratings: { home: number; away: number; home_advantage: number };
  without_strength: Triple;
  without_home: Triple;
}

export interface Match {
  id: string;
  home: Team;
  away: Team;
  day: string;
  kickoff: string;
  status: string;
  decision: string;
  cutoff: string;
  state: "preview" | "saved" | "missing";
  saved_at: string | null;
  prediction: Prediction | null;
  problems: string[];
  bet: null;
}

export interface Market {
  id: string; name: string; state: "none"; block: string; count: number; target: number; reason: string;
}

export interface Home {
  now: string;
  next_decision: { at: string; day: string; matches: number } | null;
  days: { day: string; decision: string; matches: Match[] }[];
  markets: Market[];
  attribution: string;
  updated: string;
}

export interface MatchDetail extends Match { markets: Market[]; attribution: string; updated: string }

export interface HistoryItem {
  fixture: string; day: string; home: Team; away: Team; decision: string; saved: string;
  status: "pending" | "closed" | "missed" | "withdrawn";
  score: [number, number] | null; corrected: boolean; model: string | null; phase: string | null;
  evaluable: boolean; reason: string | null; problems: string[]; elo: Triple | null;
}

export interface History {
  items: HistoryItem[];
  counts: Record<HistoryItem["status"], number>;
}

export interface Status {
  model: string;
  data_version: string;
  history: { version: string; counts: { dev: number; sealed: number }; totals: { rejected: number; conflicts: number } };
  season: { label: string; results: number; pending: { home: string; away: string; day: string; reason: string }[]; fixtures: number };
  sources: Record<string, { fetched_at: string; revision: string | null }>;
  attribution: string;
}

/** Error con un mensaje que se puede mostrar. */
export class ApiError extends Error {}

export async function load<T>(path: string, signal: AbortSignal): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, { signal, headers: { Accept: "application/json" } });
  } catch (e) {
    if (signal.aborted) throw e;
    throw new ApiError("No se pudo conectar con Víspera. Comprueba que siga abierta en la consola.");
  }
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok || body === null) {
    const message = (body as { error?: unknown } | null)?.error;
    throw new ApiError(typeof message === "string" ? message : `Víspera respondió con el error ${response.status}.`);
  }
  return body as T;
}
