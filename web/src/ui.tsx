// Partes que usan varias páginas.

import { useEffect, useState } from "preact/hooks";
import type { ComponentChildren } from "preact";
import { ApiError, load } from "./api";
import type { Market, Recent, Triple } from "./api";
import { percent, shortDay } from "./format";

const REFRESH = 60_000;
/** Se envía después de una actualización manual, para volver a cargar la página. */
export const UPDATED = "vispera:updated";

export const errorText = (e: unknown) => (e instanceof ApiError ? e.message : "Ocurrió un error inesperado.");

export interface Source<T> { data?: T; error?: string; retry: () => void }

/** Consulta la API y la actualiza cada minuto si la página está visible. */
export function useData<T>(path: string): Source<T> {
  const [state, setState] = useState<{ path: string; data?: T; error?: string }>({ path });
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const control = new AbortController();
    let latest = 0;
    const run = async () => {
      const mine = ++latest;
      try {
        const data = await load<T>(path, control.signal);
        // Una respuesta atrasada no debe reemplazar a otra más reciente.
        if (!control.signal.aborted && mine === latest) setState({ path, data });
      } catch (e) {
        if (control.signal.aborted || mine !== latest) return;
        // Si ya había datos, se conservan y se muestra el error.
        setState((s) => {
          const error = errorText(e);
          return s.path === path && s.data !== undefined ? { path, data: s.data, error } : { path, error };
        });
      }
    };
    void run();
    const timer = setInterval(() => { if (!document.hidden) void run(); }, REFRESH);
    const updated = () => void run();
    addEventListener(UPDATED, updated);
    return () => {
      control.abort();
      clearInterval(timer);
      removeEventListener(UPDATED, updated);
    };
  }, [path, attempt]);
  // Al cambiar de página, no se muestran los datos de la anterior.
  const { data, error } = state.path === path ? state : { data: undefined, error: undefined };
  return {
    ...(data !== undefined ? { data } : {}), ...(error !== undefined ? { error } : {}),
    retry: () => setAttempt((n) => n + 1),
  };
}

export function Loaded<T>({ source, children }: { source: Source<T>; children: (data: T) => ComponentChildren }) {
  return (
    <>
      {source.error && (
        <div class="notice" role="alert"><div class="wrap">
          <p><b>{source.data ? "No se pudo actualizar." : "No se pudo cargar."}</b> {source.error}</p>
          <button type="button" onClick={source.retry}>Reintentar</button>
        </div></div>
      )}
      {source.data ? children(source.data) : !source.error && <p class="wrap loading" role="status">Cargando…</p>}
    </>
  );
}

export function Bar({ home, away, values }: { home: string; away: string; values: Triple }) {
  const shown = values.map((v) => percent(v));
  // Los porcentajes tienen un ancho mínimo para que siempre se puedan leer. Las barras usan la proporción exacta.
  const labels = { gridTemplateColumns: values.map((v) => `minmax(2.6em, ${v.toFixed(4)}fr)`).join(" ") };
  const bars = { gridTemplateColumns: values.map((v) => `${v.toFixed(4)}fr`).join(" ") };
  return (
    <div class="odds" role="img" aria-label={`${home} ${shown[0]}, empate ${shown[1]}, ${away} ${shown[2]}`}>
      <div class="pct" style={labels}>{shown.map((v, i) => <span key={i}>{v}</span>)}</div>
      <div class="bar" style={bars}><i /><i /><i /></div>
    </div>
  );
}

/** Explica los términos que podrían confundir. */
export function Guide() {
  return (
    <dl class="guide">
      <dt>Datos</dt>
      <dd>Los pronósticos se calculan con resultados reales. Las cuotas solo sirven para comparar.</dd>
      <dt>Piloto</dt>
      <dd>Los pronósticos y las cuotas del piloto no cuentan como evidencia.</dd>
      <dt>Sin evidencia</dt>
      <dd>No significa que falten datos, sino que faltan pruebas para recomendar ese mercado.</dd>
      <dt>Vista previa</dt>
      <dd>
        El pronóstico puede cambiar hasta el cierre. Si indica que faltan datos, abre el partido para ver cuáles. Es
        normal en partidos lejanos.
      </dd>
      <dt>Guardado</dt>
      <dd>Se guardó antes del cierre y ya no cambia.</dd>
      <dt>No se guardó</dt>
      <dd>El cierre pasó sin un pronóstico. No se calcula después.</dd>
    </dl>
  );
}

export function Legend() {
  return (
    <div class="legend">
      <span class="c-home">Local</span><span class="c-draw">Empate</span><span class="c-away">Visitante</span>
    </div>
  );
}

/** El motivo sale de la API, no de un texto fijo. */
export function marketReason(markets: Market[]): string {
  return [...new Set(markets.map((m) => m.reason))].join(". ") + ".";
}

const RESULTS: Record<Recent["result"], string> = { won: "Ganó", drawn: "Empató", lost: "Perdió" };

export function RecentList({ items }: { items: Recent[] }) {
  if (items.length === 0) return <p>Todavía no hay resultados confirmados esta temporada.</p>;
  return (
    <ul class="facts">
      {items.map((r) => (
        <li key={r.day + r.home.id}>
          <span>{r.home.name} {r.score[0]}-{r.score[1]} {r.away.name}<small>{shortDay(r.day)}</small></span>
          <b>{RESULTS[r.result]}</b>
        </li>
      ))}
    </ul>
  );
}

/** Celda de tabla que muestra su nombre en celular. */
export function Cell({ label, children }: { label: string; children: ComponentChildren }) {
  return <td data-l={label}><span class="v">{children}</span></td>;
}
