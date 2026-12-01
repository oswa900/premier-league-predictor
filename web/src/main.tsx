import { render } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import type { ComponentChildren } from "preact";
import "./styles.css";
import { ApiError, load } from "./api";
import type { History, HistoryItem, Home, Market, Match, MatchDetail, Status, Triple } from "./api";
import {
  dayInMexico, inLondon, inMexico, longDay, momentInMexico, percents, plural, points, shortDay, tabDay,
} from "./format";

const REFRESH = 60_000;

/** Consulta la API y la actualiza cada minuto si la página está visible. */
function useData<T>(path: string) {
  const [state, setState] = useState<{ path: string; data?: T; error?: string }>({ path });
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const control = new AbortController();
    const run = async () => {
      try {
        const data = await load<T>(path, control.signal);
        if (!control.signal.aborted) setState({ path, data });
      } catch (e) {
        if (control.signal.aborted) return;
        const error = e instanceof ApiError ? e.message : "Ocurrió un error inesperado.";
        // Si ya había datos, se conservan y se muestra el error.
        setState((s) => ({ path, data: s.path === path ? s.data : undefined, error }));
      }
    };
    void run();
    const timer = setInterval(() => { if (!document.hidden) void run(); }, REFRESH);
    return () => { control.abort(); clearInterval(timer); };
  }, [path, attempt]);
  // Al cambiar de página, no se muestran los datos de la anterior.
  const current = state.path === path ? state : { path };
  return { ...current, retry: () => setAttempt((n) => n + 1) } as
    { data?: T; error?: string; retry: () => void };
}

function Loaded<T>({ source, children }: {
  source: { data?: T; error?: string; retry: () => void };
  children: (data: T) => ComponentChildren;
}) {
  return (
    <>
      {source.error && (
        <div class="wrap notice" role="alert">
          <p><b>{source.data ? "No se pudo actualizar." : "No se pudo cargar."}</b> {source.error}</p>
          <button type="button" onClick={source.retry}>Reintentar</button>
        </div>
      )}
      {source.data ? children(source.data) : !source.error && <p class="wrap loading" role="status">Cargando…</p>}
    </>
  );
}

function Bar({ match, values }: { match: Match; values: Triple }) {
  const shown = percents(values);
  const columns = { gridTemplateColumns: values.map((v) => `minmax(2.6em, ${v.toFixed(4)}fr)`).join(" ") };
  const bars = { gridTemplateColumns: values.map((v) => `${v.toFixed(4)}fr`).join(" ") };
  return (
    <div class="odds" role="img"
      aria-label={`${match.home.name} ${shown[0]}%, empate ${shown[1]}%, ${match.away.name} ${shown[2]}%`}>
      <div class="pct" style={columns}>{shown.map((v, i) => <span key={i}>{v}%</span>)}</div>
      <div class="bar" style={bars}><i /><i /><i /></div>
    </div>
  );
}

const STATES: Record<Match["state"], [string, string]> = {
  preview: ["Vista previa", "Puede cambiar"],
  saved: ["Guardado", "Ya no cambia"],
  missing: ["Sin pronóstico", "No se guardó a tiempo"],
};

function Row({ match }: { match: Match }) {
  const [title, detail] = STATES[match.state];
  return (
    <a class="match" href={`#partido/${match.id}`}>
      <div class="teams"><span>{match.home.name}</span><span>{match.away.name}</span></div>
      {match.prediction ? <Bar match={match} values={match.prediction.elo} /> : <div class="odds" />}
      <div class="verdict"><b>{title}</b>{detail}</div>
    </a>
  );
}

function NoBet({ markets }: { markets: Market[] }) {
  const reasons = [...new Set(markets.map((m) => m.reason))];
  return <>Ningún mercado tiene evidencia suficiente. {reasons.join(". ")}. Los pronósticos son informativos.</>;
}

function HomePage({ selected }: { selected: string }) {
  return (
    <Loaded source={useData<Home>("/api/home")}>
      {(home) => {
        const next = home.next_decision;
        const day = home.days.find((d) => d.day === selected)
          ?? home.days.find((d) => d.day === next?.day) ?? home.days[0];
        const slots = new Map<string, Match[]>();
        for (const m of day?.matches ?? []) slots.set(m.kickoff, [...(slots.get(m.kickoff) ?? []), m]);
        return (
          <>
            <section class="cutoff"><div class="wrap">
              {next ? (
                <>
                  <div><div class="label">Próximo cierre, {dayInMexico(next.at)}</div>
                    <div class="time">{inMexico(next.at)}</div></div>
                  <p class="what">
                    Después de esta hora ya no cambian los pronósticos
                    de {next.matches === 1 ? "1 partido" : `${next.matches} partidos`} del {longDay(next.day).toLowerCase()}.
                  </p>
                  <div class="zone label"><b>{inLondon(next.at)}</b>hora de Londres</div>
                </>
              ) : <p class="what">No hay cierres en los próximos 14 días.</p>}
            </div></section>
            <div class="wrap">
              <nav class="days" aria-label="Días con partidos">
                {home.days.map((d) => (
                  <a key={d.day} href={`#partidos/${d.day}`} aria-current={d === day ? "date" : undefined}>
                    <b>{tabDay(d.day)}</b> {plural(d.matches.length, "partido", "partidos")}
                  </a>
                ))}
              </nav>
              <div class="home">
                <section>
                  {day ? (
                    <>
                      <div class="headline"><h1>{longDay(day.day)}</h1>
                        <div class="legend"><span class="c-home">Local</span><span class="c-draw">Empate</span><span class="c-away">Visitante</span></div>
                      </div>
                      <p><b>Sin apuesta.</b> <NoBet markets={home.markets} /></p>
                      {[...slots].map(([kickoff, matches]) => (
                        <div class="slot" key={kickoff}>
                          <div class="when"><b>{inMexico(kickoff)}</b><span class="small">{inLondon(kickoff)} en Londres</span></div>
                          <div>{matches.map((m) => <Row key={m.id} match={m} />)}</div>
                        </div>
                      ))}
                    </>
                  ) : <h1>No hay partidos en los próximos 14 días</h1>}
                </section>
                <aside>
                  <section>
                    <h2>Evidencia por mercado</h2>
                    <p class="small">Para recomendar, un mercado debe superar todas sus pruebas.</p>
                    {home.markets.map((m) => (
                      <div class="market" key={m.id}>
                        <div>{m.name}<span>{m.count} de {m.target}</span></div>
                        <p class="small">Sin evidencia. Bloque {m.block}.</p>
                      </div>
                    ))}
                  </section>
                  <section>
                    <h2>Datos</h2>
                    <p class="small">Resultados consultados el {momentInMexico(home.updated)}.</p>
                  </section>
                </aside>
              </div>
            </div>
          </>
        );
      }}
    </Loaded>
  );
}

function Range({ name, kind, elo, frequency, shown, shownFrequency }: {
  name: string; kind: string; elo: number; frequency: number; shown: number; shownFrequency: number;
}) {
  return (
    <div class={`range c-${kind}`}>
      <span class="name">{name}</span>
      <div class="track" aria-hidden="true">
        <u style={{ left: `${frequency * 100}%` }} /><b style={{ left: `${elo * 100}%` }} />
      </div>
      <span class="val">{shown}%<small>Frecuencia {shownFrequency}%</small></span>
    </div>
  );
}

function stateText(m: Match): string {
  if (m.state === "saved") return `Pronóstico guardado el ${momentInMexico(m.saved_at!)}. Ya no cambia.`;
  if (m.state === "preview") return `Es una vista previa: puede cambiar hasta el cierre, el ${momentInMexico(m.decision)}.`;
  return `No se guardó un pronóstico antes del cierre, el ${momentInMexico(m.decision)}. No se calcula después.`;
}

function MatchPage({ id }: { id: string }) {
  return (
    <Loaded source={useData<MatchDetail>(`/api/matches/${encodeURIComponent(id)}`)}>
      {(m) => {
        const p = m.prediction;
        const elo = p && percents(p.elo);
        const frequency = p && percents(p.frequency);
        return (
          <>
            <section class="versus"><div class="wrap">
              <a class="meta" href={`#partidos/${m.day}`}>Volver a partidos</a>
              <h1>
                <span>{m.home.name}</span>
                <b>{inMexico(m.kickoff)}<small>{inLondon(m.kickoff)} en Londres</small></b>
                <span>{m.away.name}</span>
              </h1>
              <div class="meta">
                <span>{longDay(m.day)}</span>
                <span>Cierre: {dayInMexico(m.decision)}, {inMexico(m.decision)} ({inLondon(m.decision)} en Londres)</span>
                <span>Resultados permitidos hasta el {shortDay(m.cutoff)}</span>
              </div>
            </div></section>
            <div class="wrap detail">
              <section class="block w12 nobet">
                <strong>Sin apuesta</strong>
                <div><p><NoBet markets={m.markets} /></p><p class="small">{stateText(m)}</p></div>
              </section>
              {m.problems.length > 0 && (
                <section class="block w12 warning">
                  <h2>{m.state === "saved" ? "Datos que faltaban al guardarlo" : "Faltan datos"}</h2>
                  <ul>{m.problems.map((x) => <li key={x}>{x}</li>)}</ul>
                </section>
              )}
              {p && elo && frequency && (
                <>
                  <section class="block w7">
                    <h2>Resultado</h2>
                    <p class="small">El punto es Elo, que tiene en cuenta la fuerza de los equipos. El triángulo es la frecuencia histórica de la Premier.</p>
                    {([["home", m.home.name], ["draw", "Empate"], ["away", m.away.name]] as const).map(([kind, name], i) => (
                      <Range key={kind} kind={kind} name={name} elo={p.elo[i]!} frequency={p.frequency[i]!}
                        shown={elo[i]!} shownFrequency={frequency[i]!} />
                    ))}
                    <div class="axis" aria-hidden="true"><span>0%</span><span>50%</span><span>100%</span></div>
                  </section>
                  <section class="block w5">
                    <h2>Datos que influyen</h2>
                    <p class="small">
                      Cuánto suma cada dato a la probabilidad de que gane {m.home.name}, al compararla con el mismo
                      cálculo sin ese dato. Son asociaciones, no causas, y no se deben sumar.
                    </p>
                    <ul class="facts">
                      <li><span>Fuerza: {Math.round(p.ratings.home)} y {Math.round(p.ratings.away)}</span><b>{points(p.elo[0] - p.without_strength[0])}</b></li>
                      <li><span>Jugar en casa: {p.ratings.home_advantage} puntos de Elo</span><b>{points(p.elo[0] - p.without_home[0])}</b></li>
                    </ul>
                  </section>
                  <section class="block w12 small">
                    <p>
                      Modelo piloto {p.model}. Sus valores son fijos y no se han ajustado ni evaluado. Todavía no calcula
                      la incertidumbre, los goles, el hándicap ni las cuotas. No cuenta como evidencia.
                    </p>
                  </section>
                </>
              )}
            </div>
          </>
        );
      }}
    </Loaded>
  );
}

const OUTCOMES: Record<HistoryItem["status"], string> = {
  pending: "Pendiente", closed: "Cerrado", missed: "Perdido", withdrawn: "Retirado",
};

function HistoryPage() {
  return (
    <Loaded source={useData<History>("/api/history")}>
      {({ items, counts }) => (
        <div class="wrap page">
          <h1>Historial</h1>
          <p class="lead">Incluye los pronósticos guardados, los que no se guardaron a tiempo y los retirados. Los pronósticos piloto no cuentan como evidencia.</p>
          <dl class="counts">
            {(Object.keys(OUTCOMES) as HistoryItem["status"][]).map((s) => (
              <div key={s}><dt>{OUTCOMES[s]}</dt><dd>{counts[s]}</dd></div>
            ))}
          </dl>
          {items.length === 0 ? <p>Todavía no hay registros. Los pronósticos se guardan durante la hora anterior a cada cierre.</p> : (
            <table>
              <thead><tr><th>Partido</th><th>Fecha en Londres</th><th>Local, empate y visitante</th><th>Resultado</th><th>Estado</th></tr></thead>
              <tbody>{items.map((i) => (
                <tr key={i.fixture}>
                  <td><span>{i.home.name} - {i.away.name}</span></td>
                  <td data-l="Fecha en Londres">{shortDay(i.day)}</td>
                  <td data-l="Local, empate y visitante">{i.elo ? percents(i.elo).map((v) => `${v}%`).join(" / ") : "Sin pronóstico"}</td>
                  <td data-l="Resultado">{i.score ? `${i.score[0]}-${i.score[1]}${i.corrected ? " (corregido)" : ""}` : "-"}</td>
                  <td data-l="Estado"><span class="v">{OUTCOMES[i.status]}
                    {i.reason ? <small>{i.reason}</small>
                      : i.problems.length > 0 && <small>{i.problems.join(". ")}</small>}</span></td>
                </tr>
              ))}</tbody>
            </table>
          )}
        </div>
      )}
    </Loaded>
  );
}

function DataPage() {
  return (
    <Loaded source={useData<Status>("/api/status")}>
      {(s) => (
        <div class="wrap page">
          <h1>Datos</h1>
          <section class="block">
            <h2>Temporada {s.season.label}</h2>
            <p>
              {plural(s.season.results, "resultado confirmado", "resultados confirmados")} por al menos dos
              fuentes, {s.season.pending.length} sin confirmar y {plural(s.season.fixtures, "partido sin terminar", "partidos sin terminar")}.
            </p>
            {s.season.pending.length > 0 && (
              <ul>{s.season.pending.map((p) => <li key={p.home + p.away}>{shortDay(p.day)}, {p.home} - {p.away}: {p.reason}</li>)}</ul>
            )}
          </section>
          <section class="block">
            <h2>Fuentes de la temporada</h2>
            <table>
              <thead><tr><th>Fuente</th><th>Última descarga (México)</th></tr></thead>
              <tbody>{Object.entries(s.sources).map(([name, o]) => (
                <tr key={name}><td><span>{name}</span></td><td data-l="Última descarga (México)">{momentInMexico(o.fetched_at)}</td></tr>
              ))}</tbody>
            </table>
          </section>
          <section class="block">
            <h2>Datos históricos</h2>
            <p>
              {plural(s.history.counts.dev, "partido", "partidos")} de desarrollo
              y {plural(s.history.counts.sealed, "partido reservado", "partidos reservados")} para la prueba y el
              flujo en vivo. {plural(s.history.totals.rejected, "rechazado", "rechazados")}
              {" y "}{plural(s.history.totals.conflicts, "conflicto registrado", "conflictos registrados")}.
            </p>
            <p class="small">Versión histórica {s.history.version}. Versión en vivo {s.data_version}. Modelo {s.model}.</p>
          </section>
        </div>
      )}
    </Loaded>
  );
}

const PAGES = [["partidos", "Partidos"], ["historial", "Historial"], ["datos", "Datos"]] as const;

function useRoute(): [string, string] {
  const read = (): [string, string] => {
    const [page = "", arg = ""] = location.hash.slice(1).split("/");
    return [page || "partidos", arg];
  };
  const [route, setRoute] = useState(read);
  useEffect(() => {
    const change = () => setRoute(read());
    addEventListener("hashchange", change);
    return () => removeEventListener("hashchange", change);
  }, []);
  return route;
}

function ThemeButton() {
  const [theme, setTheme] = useState(document.documentElement.dataset.theme);
  const next = theme === "dark" ? "light" : "dark";
  const change = () => {
    document.documentElement.dataset.theme = next;
    setTheme(next);
    try { localStorage.setItem("theme", next); } catch { /* El tema cambia, pero no se recuerda. */ }
  };
  return <button type="button" onClick={change}>{next === "dark" ? "Modo oscuro" : "Modo claro"}</button>;
}

function App() {
  const [page, arg] = useRoute();
  const main = useRef<HTMLElement>(null);
  const first = useRef(true);
  const place = page === "partido" ? `${page}/${arg}` : page;
  useEffect(() => {
    // Al cambiar de página, el foco pasa al contenido. Cambiar de día no mueve la pantalla.
    if (first.current) { first.current = false; return; }
    scrollTo(0, 0);
    main.current?.focus({ preventScroll: true });
  }, [place]);
  const section = page === "partido" ? "partidos" : page;
  return (
    <>
      <a class="skip" href="#contenido" onClick={(e) => { e.preventDefault(); main.current?.focus(); }}>Ir al contenido</a>
      <header class="top"><div class="wrap">
        <a class="mark" href="#partidos">Víspera</a>
        <nav aria-label="Secciones">{PAGES.map(([id, name]) => (
          <a key={id} href={`#${id}`} aria-current={id === section ? "page" : undefined}>{name}</a>
        ))}</nav>
        <ThemeButton />
      </div></header>
      <main ref={main} id="contenido" tabIndex={-1}>
        {page === "partidos" ? <HomePage selected={arg} />
          : page === "partido" ? <MatchPage key={arg} id={arg} />
          : page === "historial" ? <HistoryPage />
          : page === "datos" ? <DataPage />
          : <div class="wrap page"><h1>Esta página no existe</h1><p><a href="#partidos">Ver los partidos</a></p></div>}
      </main>
      <footer><div class="wrap small">
        <strong>Solo para mayores de 18 años.</strong>
        <p>Las probabilidades son estimaciones y no garantizan aciertos ni ganancias. Apostar puede hacerte perder dinero. Si deja de ser un juego, busca ayuda.</p>
        <p>Football data provided by the Football-Data.org API. Resultados comprobados con <a href="https://en.wikipedia.org/wiki/2026%E2%80%9327_Premier_League" rel="noreferrer">Wikipedia</a> (CC BY-SA 4.0). Datos históricos de openfootball (CC0), comprobados con Wikipedia y <a href="https://doi.org/10.5281/zenodo.23348754" rel="noreferrer">football-charts</a> (CC BY 4.0).</p>
        <p>Proyecto independiente, sin relación con la Premier League ni con los clubes.</p>
      </div></footer>
    </>
  );
}

render(<App />, document.getElementById("app")!);
