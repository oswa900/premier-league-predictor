// Las demás páginas.

import { useState } from "preact/hooks";
import { send } from "./api";
import type {
  BriefMatch, Calendar, CalendarMatch, CaptureItem, Difference, ForecastRow, Forecasts, History, HistoryItem, Home,
  ModelKey, Option, Performance, Simulation, Standings, Status, Strength, Team, TeamDetail, Teams,
} from "./api";
import {
  GROUPS, bookName, dayInMexico, groupName, inLondon, inMexico, longDay, minimum, momentInMexico, monthName, odds,
  optionName, percent, plural, seasonName, shortDay, shortMoment, signed, signedPercent, tabDay, targetName,
} from "./format";
import { PredictionBlocks } from "./match";
import { Bar, Cell, Guide, Legend, Loaded, RecentList, errorText, marketReason, useData } from "./ui";

// Portada

const STATES: Record<BriefMatch["state"], string> = {
  preview: "Vista previa", saved: "Guardado", missing: "No se guardó",
};

function MatchRow({ m }: { m: BriefMatch }) {
  return (
    <a class="match" href={`#partido/${m.id}`}>
      <div class="teams"><span>{m.home.name}</span><span>{m.away.name}</span></div>
      {m.outcomes ? <Bar home={m.home.name} away={m.away.name} values={m.outcomes} /> : <div class="odds" />}
      <div class="verdict">
        {m.over25 !== null ? <><b>{percent(m.over25)}</b>Más de 2.5 goles</> : <b>Sin pronóstico</b>}
        <small>{STATES[m.state]}{m.problems.length > 0 ? ", faltan datos" : ""}</small>
      </div>
    </a>
  );
}

export function HomePage({ selected }: { selected: string }) {
  return (
    <Loaded source={useData<Home>("/api/home")}>
      {(home) => {
        const next = home.next_decision;
        const day = home.days.find((d) => d.day === selected)
          ?? home.days.find((d) => d.day === next?.day) ?? home.days[0];
        const slots = new Map<string, BriefMatch[]>();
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
                    de {plural(next.matches, "partido", "partidos")} del {longDay(next.day).toLowerCase()}.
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
                      <div class="headline"><h1>{longDay(day.day)}</h1><Legend /></div>
                      <p>
                        <b>Sin apuesta.</b> {marketReason(home.markets)} Los pronósticos son informativos y se calculan con
                        resultados de partidos ya jugados.
                      </p>
                      {[...slots].map(([kickoff, matches]) => (
                        <div class="slot" key={kickoff}>
                          <div class="when"><b>{inMexico(kickoff)}</b><span class="small">{inLondon(kickoff)} en Londres</span></div>
                          <div>{matches.map((m) => <MatchRow key={m.id} m={m} />)}</div>
                        </div>
                      ))}
                    </>
                  ) : <h1>No hay partidos en los próximos 14 días</h1>}
                </section>
                <aside>
                  <section>
                    <h2>Evidencia por mercado</h2>
                    <p class="small">{marketReason(home.markets)}</p>
                    {home.markets.map((m) => (
                      <div class="market" key={m.id}><div>{m.name}<span>Sin evidencia</span></div></div>
                    ))}
                  </section>
                  <section>
                    <h2>Capturas de cuotas</h2>
                    <p class="small">
                      {home.captures.last ? `La última fue el ${momentInMexico(home.captures.last)}.` : "Todavía no hay capturas del piloto."}
                      {" "}{home.captures.total_problems > 0 && (
                        <a href="#historial">{plural(home.captures.total_problems, "fallida o perdida", "fallidas o perdidas")}</a>
                      )}
                    </p>
                  </section>
                  <section>
                    <h2>Datos</h2>
                    <p class="small">Resultados consultados el {momentInMexico(home.updated)}.</p>
                  </section>
                  <section>
                    <h2>Cómo leer los pronósticos</h2>
                    <Guide />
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

// Calendario

const FIXTURE: Record<string, string> = {
  TIMED: "Horario confirmado", SCHEDULED: "Horario por confirmar", POSTPONED: "Aplazado", CANCELLED: "Cancelado",
  SUSPENDED: "Suspendido", IN_PLAY: "En juego", PAUSED: "En descanso", AWARDED: "Resultado administrativo",
};

function FixtureList({ matches }: { matches: CalendarMatch[] }) {
  return (
    <table>
      <thead><tr><th>Partido</th><th>Fecha en Londres</th><th>México</th><th>Londres</th><th>Estado</th></tr></thead>
      <tbody>{matches.map((m) => {
        // Las horas provisionales no se muestran como si fueran reales.
        const timed = m.status !== "SCHEDULED" && m.status !== "POSTPONED" && m.status !== "CANCELLED";
        return (
          <tr key={m.id}>
            <td><span>{m.home.name} - {m.away.name}</span></td>
            <Cell label="Fecha en Londres">{shortDay(m.day)}</Cell>
            <Cell label="México">{timed ? shortMoment(m.kickoff) : "Por confirmar"}</Cell>
            <Cell label="Londres">{timed ? inLondon(m.kickoff) : "Por confirmar"}</Cell>
            <Cell label="Estado">{m.score ? <b>{m.score[0]}-{m.score[1]}</b> : FIXTURE[m.status] ?? m.status}</Cell>
          </tr>
        );
      })}</tbody>
    </table>
  );
}

export function CalendarPage() {
  const [month, setMonth] = useState("");
  const [team, setTeam] = useState("");
  return (
    <Loaded source={useData<Calendar>("/api/calendar")}>
      {(c) => {
        const months = [...new Set(c.matches.map((m) => m.day.slice(0, 7)))];
        const teams = new Map<string, Team>(c.matches.flatMap((m) => [[m.home.id, m.home], [m.away.id, m.away]]));
        const pending = c.matches.find((m) => !m.score)?.day.slice(0, 7);
        const current = month || pending || months[months.length - 1]!;
        const shown = c.matches.filter((m) =>
          m.day.startsWith(current) && (!team || m.home.id === team || m.away.id === team));
        return (
          <div class="wrap page">
            <h1>Calendario {c.season}</h1>
            <div class="filters">
              <label class="field">Mes
                <select id="calendar-month" value={current} onChange={(e) => setMonth(e.currentTarget.value)}>
                  {months.map((m) => <option key={m} value={m}>{monthName(`${m}-01`)}</option>)}
                </select></label>
              <label class="field">Equipo
                <select id="calendar-team" value={team} onChange={(e) => setTeam(e.currentTarget.value)}>
                  <option value="">Todos</option>
                  {[...teams.values()].sort((a, b) => a.name.localeCompare(b.name)).map((t) => (
                    <option key={t.id} value={t.id}>{t.name}</option>
                  ))}
                </select></label>
            </div>
            <p class="small">Los marcadores están confirmados por al menos dos fuentes. Los horarios pueden cambiar.</p>
            {shown.length > 0 ? <FixtureList matches={shown} /> : <p>No hay partidos con esos filtros.</p>}
          </div>
        );
      }}
    </Loaded>
  );
}

// Pronósticos

const PAGE_SIZE = 40;

export function ForecastsPage() {
  const [view, setView] = useState<"likely" | "value">("likely");
  const [day, setDay] = useState("");
  const [market, setMarket] = useState("");
  const [least, setLeast] = useState(0);
  const [complete, setComplete] = useState(false);
  const [limit, setLimit] = useState(PAGE_SIZE);
  const change = (f: () => void) => { f(); setLimit(PAGE_SIZE); };
  return (
    <Loaded source={useData<Forecasts>("/api/forecasts")}>
      {(f) => {
        const days = [...new Set(f.items.map((r) => r.day))].sort();
        const passes = (r: ForecastRow) =>
          (!day || r.day === day) && (!market || r.option.market === market) && (!complete || r.complete)
          && r.option.probability >= least && (view === "likely" || r.option.value !== null);
        const rows = f.items.filter(passes).sort((a, b) => view === "likely"
          ? b.option.probability - a.option.probability : b.option.value! - a.option.value!);
        const anyPrice = f.items.some((r) => r.option.value !== null);
        return (
          <div class="wrap page">
            <h1>Pronósticos</h1>
            <p class="lead"><b>Sin apuesta.</b> {marketReason(f.markets)} Ninguna de estas listas es una recomendación.</p>
            <div class="switch" role="group" aria-label="Tipo de lista">
              {([["likely", "Más probables"], ["value", "Valor simulado"]] as const).map(([id, name]) => (
                <button key={id} type="button" aria-pressed={view === id} onClick={() => change(() => setView(id))}>{name}</button>
              ))}
            </div>
            <p class="small">
              {view === "likely"
                ? "Están ordenados por probabilidad. Una probabilidad alta no significa que la cuota tenga valor."
                : `Están ordenados por valor esperado. "Cumple" indica que, con el margen de seguridad, el valor es de ${percent(f.min_value)} o más. Es una simulación sin evidencia.`}
              {" "}En las líneas con devolución, la probabilidad no cuenta la parte devuelta.
            </p>
            <div class="filters">
              <label class="field">Fecha en Londres
                <select id="forecast-day" value={day} onChange={(e) => { const v = e.currentTarget.value; change(() => setDay(v)); }}>
                  <option value="">Todas</option>{days.map((d) => <option key={d} value={d}>{longDay(d)}</option>)}
                </select></label>
              <label class="field">Mercado
                <select id="forecast-market" value={market} onChange={(e) => { const v = e.currentTarget.value; change(() => setMarket(v)); }}>
                  <option value="">Todos</option>{GROUPS.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
                </select></label>
              <label class="field">Probabilidad mínima
                <select id="forecast-least" value={least} onChange={(e) => { const v = Number(e.currentTarget.value); change(() => setLeast(v)); }}>
                  {[0, 0.4, 0.5, 0.6, 0.7, 0.8].map((v) => <option key={v} value={v}>{v ? percent(v) : "Cualquiera"}</option>)}
                </select></label>
              <label class="check">
                <input id="forecast-complete" type="checkbox" checked={complete}
                  onChange={(e) => { const v = e.currentTarget.checked; change(() => setComplete(v)); }} />
                Solo con datos completos
              </label>
            </div>
            <p role="status">{plural(rows.length, "opción", "opciones")}</p>
            {rows.length === 0 ? (
              <p>{view === "value" && !anyPrice
                ? "No hay cuotas vigentes guardadas para calcular el valor."
                : "Ninguna opción cumple estos filtros."}</p>
            ) : (
              <>
                <table class="choices">
                  <thead><tr>
                    <th>Opción</th><th>Partido</th><th>Probabilidad</th><th>Cuota mínima</th><th>Cuota mostrada</th>
                    <th>Valor esperado</th><th>Estado</th>
                  </tr></thead>
                  <tbody>{rows.slice(0, limit).map((r) => {
                    const o: Option = r.option;
                    return (
                      <tr key={r.id + r.day + o.key}>
                        <td><span>{optionName(o, r.home, r.away)}<small>{groupName(o.market)}</small></span></td>
                        <Cell label="Partido"><a href={`#partido/${r.id}`}>{r.home.name} - {r.away.name}</a>
                          <small>{shortMoment(r.kickoff)}</small></Cell>
                        <Cell label="Probabilidad">{percent(o.probability)}
                          <small>{percent(o.low)} a {percent(o.high)}</small></Cell>
                        <Cell label="Cuota mínima">{minimum(o.minimum_odds)}</Cell>
                        <Cell label="Cuota mostrada">{o.price
                          ? <>{odds(o.price.odds)}<small>{bookName(o.price.book)}, {shortMoment(o.price.updated)}</small></> : "Sin cuota"}</Cell>
                        <Cell label="Valor esperado">{o.value !== null
                          ? <>{signedPercent(o.value)}<small>{o.simulated ? "Cumple" : "No cumple"}</small></>
                          : o.price ? "Cuota antigua" : "Sin cuota"}</Cell>
                        <Cell label="Estado">Sin evidencia
                          <small>{r.state === "saved" ? "Guardado" : "Vista previa"}{r.complete ? "" : ", faltan datos"}</small></Cell>
                      </tr>
                    );
                  })}</tbody>
                </table>
                {rows.length > limit && (
                  <button type="button" class="more" onClick={() => setLimit(limit + PAGE_SIZE)}>
                    Mostrar más ({plural(rows.length - limit, "opción", "opciones")})
                  </button>
                )}
              </>
            )}
          </div>
        );
      }}
    </Loaded>
  );
}

// Tabla y equipos

export function TablePage() {
  return (
    <Loaded source={useData<Standings>("/api/table")}>
      {(t) => (
        <div class="wrap page">
          <h1>Tabla {t.season}</h1>
          <p class="lead">
            Se calcula con resultados confirmados por al menos dos fuentes
            {t.unconfirmed > 0 ? `; faltan ${plural(t.unconfirmed, "resultado por confirmar", "resultados por confirmar")}` : ""}.
            Desempata por diferencia de goles y goles a favor. Si continúa el empate, usa el orden alfabético, así que
            puede ser distinta a la tabla oficial.
          </p>
          <table class="standings">
            <thead><tr>
              <th>Equipo</th>
              {[["PJ", "Partidos jugados"], ["G", "Ganados"], ["E", "Empatados"], ["P", "Perdidos"], ["GF", "Goles a favor"],
                ["GC", "Goles en contra"], ["DG", "Diferencia de goles"], ["Pts", "Puntos"]].map(([a, full]) => (
                <th key={a}><abbr title={full}>{a}</abbr></th>
              ))}
            </tr></thead>
            <tbody>{t.rows.map((r) => (
              <tr key={r.team.id}>
                <td><span><i class="place">{r.position}</i><a href={`#equipo/${r.team.id}`}>{r.team.name}</a></span></td>
                <td>{r.played}</td><td>{r.won}</td><td>{r.drawn}</td><td>{r.lost}</td><td>{r.for}</td><td>{r.against}</td>
                <td>{signed(r.difference, 0)}</td><td><b>{r.points}</b></td>
              </tr>
            ))}</tbody>
          </table>
          <p class="small">
            {t.deductions.length === 0 ? "No hay deducciones de puntos registradas en Víspera."
              : t.deductions.map((d) => (
                <span key={d.team.id + d.day}>{d.team.name}: −{d.points} puntos el {shortDay(d.day)} (<a href={d.source} rel="noreferrer">fuente</a>). </span>
              ))} Datos consultados el {momentInMexico(t.updated)}.
          </p>
        </div>
      )}
    </Loaded>
  );
}

/** Porcentaje frente al promedio de la liga: exp(valor) − 1. */
const versusAverage = (x: number) => signedPercent(Math.exp(x) - 1);

const StrengthNote = () => (
  <p class="small">
    El ataque indica cuántos goles más o menos marcaría el equipo, según el modelo, frente al promedio de los equipos de
    esta temporada. La defensa indica lo mismo para los goles que permitiría: un valor negativo es mejor.
  </p>
);

const strengthText = (s: Strength | null) => (s
  // La defensa se muestra como cambio en los goles que permitiría el equipo.
  ? { attack: versusAverage(s.attack), defense: versusAverage(-s.defense) }
  : { attack: "Sin datos", defense: "Sin datos" });

export function TeamsPage() {
  return (
    <Loaded source={useData<Teams>("/api/teams")}>
      {(t) => (
        <div class="wrap page">
          <h1>Equipos</h1>
          <StrengthNote />
          <table>
            <thead><tr><th>Equipo</th><th>Posición</th><th>Puntos</th><th>Ataque</th><th>Defensa</th></tr></thead>
            <tbody>{t.items.map((x) => {
              const s = strengthText(x.strength);
              return (
                <tr key={x.id}>
                  <td><span><a href={`#equipo/${x.id}`}>{x.name}</a></span></td>
                  <Cell label="Posición">{x.position}</Cell><Cell label="Puntos">{x.points}</Cell>
                  <Cell label="Ataque">{s.attack}</Cell><Cell label="Defensa">{s.defense}</Cell>
                </tr>
              );
            })}</tbody>
          </table>
          <p class="small">Modelo {t.model.configuration}, con datos hasta el {shortDay(t.model.cutoff)}.</p>
        </div>
      )}
    </Loaded>
  );
}

export function TeamPage({ id }: { id: string }) {
  return (
    <Loaded source={useData<TeamDetail>(`/api/teams/${encodeURIComponent(id)}`)}>
      {(t) => {
        const s = strengthText(t.strength);
        return (
          <div class="wrap page">
            <p><a href="#equipos">Volver a equipos</a></p>
            <h1>{t.team.name}</h1>
            <dl class="counts">
              <div><dt>Posición</dt><dd>{t.table.position}</dd></div>
              <div><dt>Puntos</dt><dd>{t.table.points}</dd></div>
              <div><dt>Goles</dt><dd>{t.table.for}-{t.table.against}</dd></div>
              <div><dt>Ataque</dt><dd>{s.attack}</dd></div>
              <div><dt>Defensa</dt><dd>{s.defense}</dd></div>
            </dl>
            <StrengthNote />
            <section class="block"><h2>Próximos partidos</h2>
              {t.next.length > 0 ? <FixtureList matches={t.next} /> : <p>No hay más partidos pendientes.</p>}</section>
            <section class="block"><h2>Últimos partidos</h2><RecentList items={t.recent} /></section>
          </div>
        );
      }}
    </Loaded>
  );
}

// Simulador

export function SimulatorPage() {
  const [home, setHome] = useState("");
  const [away, setAway] = useState("");
  const [result, setResult] = useState<Simulation | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async (e: Event) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      setResult(await send<Simulation>("/api/simulate", { home, away }));
    } catch (x) {
      setResult(null);
      setError(errorText(x));
    } finally {
      setBusy(false);
    }
  };
  // Si cambia un equipo, el resultado anterior ya no corresponde.
  const pick = (set: (v: string) => void) => (e: { currentTarget: HTMLSelectElement }) => {
    set(e.currentTarget.value);
    setResult(null);
    setError("");
  };
  return (
    <Loaded source={useData<Teams>("/api/teams")}>
      {(t) => {
        const select = (id: string, value: string, set: (v: string) => void, label: string) => (
          <label class="field">{label}
            <select id={id} value={value} onChange={pick(set)} required>
              <option value="">Elige un equipo</option>
              {t.items.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
            </select></label>
        );
        return (
          <>
            <div class="wrap page">
              <h1>Simulador</h1>
              <p class="lead">
                Calcula un partido hipotético con el modelo activo y los datos hasta el {shortDay(t.model.cutoff)}. No
                se guarda en el historial y no recomienda apuestas.
              </p>
              <form class="filters" onSubmit={submit}>
                {select("sim-home", home, setHome, "Local")}
                {select("sim-away", away, setAway, "Visitante")}
                <button type="submit" class="primary" disabled={busy}>{busy ? "Calculando…" : "Simular"}</button>
              </form>
              {error && <p class="warning" role="alert">{error}</p>}
            </div>
            {result && (
              <div class="wrap detail" id="simulation">
                <h2 class="w12 title">{result.home.name} - {result.away.name}</h2>
                <PredictionBlocks p={result.prediction} market={null} home={result.home} away={result.away} />
              </div>
            )}
          </>
        );
      }}
    </Loaded>
  );
}

// Historial

const OUTCOMES: Record<HistoryItem["status"], [string, string]> = {
  pending: ["Pendiente", "Pendientes"], closed: ["Cerrado", "Cerrados"], missed: ["Perdido", "Perdidos"],
  withdrawn: ["Retirado", "Retirados"],
};
const CAPTURES: Record<CaptureItem["status"], [string, string]> = {
  captured: ["Correcta", "Correctas"], failed: ["Fallida", "Fallidas"], missed: ["Perdida", "Perdidas"],
};
const RECORDS = 50;

export function HistoryPage() {
  const [status, setStatus] = useState<HistoryItem["status"] | "">("");
  const [captureLimit, setCaptureLimit] = useState(RECORDS);
  const [limit, setLimit] = useState(RECORDS);
  return (
    <Loaded source={useData<History>("/api/history")}>
      {(h) => {
        const rows = h.items.filter((i) => !status || i.status === status);
        return (
          <div class="wrap page">
            <h1>Historial</h1>
            <p class="lead">
              Incluye aciertos, fallos, pronósticos perdidos y retirados. Es un piloto: {h.evaluable} pronósticos
              cuentan como evidencia. Víspera no detectó cambios en los registros.
            </p>
            <dl class="counts">
              {(Object.keys(OUTCOMES) as HistoryItem["status"][]).map((s) => (
                <div key={s}><dt>{OUTCOMES[s][1]}</dt><dd>{h.counts[s]}</dd></div>
              ))}
              {h.hits.total > 0 && (
                <div><dt>Resultado más probable acertado</dt><dd>{h.hits.hit} de {h.hits.total}</dd></div>
              )}
            </dl>
            {h.items.length === 0 ? (
              <p>Todavía no hay registros. Los pronósticos se guardan durante la hora anterior a cada cierre.</p>
            ) : (
              <>
                <label class="field">Estado
                  <select id="history-status" value={status}
                    onChange={(e) => { setStatus(e.currentTarget.value as HistoryItem["status"] | ""); setLimit(RECORDS); }}>
                    <option value="">Todos</option>
                    {(Object.keys(OUTCOMES) as HistoryItem["status"][]).map((s) => <option key={s} value={s}>{OUTCOMES[s][1]}</option>)}
                  </select></label>
                {rows.length === 0 ? <p>No hay registros con ese estado.</p> : (
                  <table>
                    <thead><tr>
                      <th>Partido</th><th>Fecha en Londres</th><th>Local, empate y visitante</th><th>Resultado</th>
                      <th>Más probable</th><th>Estado</th>
                    </tr></thead>
                    <tbody>{rows.slice(0, limit).map((i) => (
                      <tr key={i.fixture}>
                        <td><span>{i.home.name} - {i.away.name}{i.model && <small>{i.model}</small>}</span></td>
                        <Cell label="Fecha en Londres">{shortDay(i.day)}</Cell>
                        <Cell label="Local, empate y visitante">
                          {i.outcomes ? i.outcomes.map((v) => percent(v)).join(" / ") : "Sin pronóstico"}
                          {i.outcomes && <small>{i.priced ? "Con cuotas" : "Sin cuotas"}</small>}</Cell>
                        <Cell label="Resultado">{i.score ? `${i.score[0]}-${i.score[1]}` : "Sin resultado"}
                          {i.corrected && <small>Marcador corregido</small>}</Cell>
                        <Cell label="Más probable">{i.hit === null ? "Sin resultado" : i.hit ? "Acertó" : "Falló"}</Cell>
                        <Cell label="Estado">{OUTCOMES[i.status][0]}
                          {i.reason && <small>{i.reason}</small>}
                          {i.problems.length > 0 && <small>{i.problems.join(". ")}</small>}</Cell>
                      </tr>
                    ))}</tbody>
                  </table>
                )}
                {rows.length > limit && (
                  <button type="button" class="more" onClick={() => setLimit(limit + RECORDS)}>Mostrar más</button>
                )}
              </>
            )}
            <section class="block">
              <h2>Capturas de cuotas</h2>
              <p class="small">Las capturas fallidas o perdidas no se repiten ni se completan después.</p>
              <dl class="counts">
                {(Object.keys(CAPTURES) as CaptureItem["status"][]).map((s) => (
                  <div key={s}><dt>{CAPTURES[s][1]}</dt><dd>{h.capture_counts[s]}</dd></div>
                ))}
              </dl>
              {h.captures.length === 0 ? <p>Todavía no hay capturas del piloto.</p> : (
                <table>
                  <thead><tr><th>Captura</th><th>Registro (México)</th><th>Créditos</th><th>Estado</th></tr></thead>
                  <tbody>{h.captures.slice(0, captureLimit).map((c) => (
                    <tr key={c.target + c.at}>
                      <td><span>{targetName(c.target)}</span></td>
                      <Cell label="Registro (México)">{momentInMexico(c.at)}</Cell>
                      <Cell label="Créditos">{c.status === "missed" ? 0 : c.cost ?? "Ver Datos"}</Cell>
                      <Cell label="Estado">{CAPTURES[c.status][0]}{c.reason && <small>{c.reason}</small>}</Cell>
                    </tr>
                  ))}</tbody>
                </table>
              )}
              {h.captures.length > captureLimit && (
                <button type="button" class="more" onClick={() => setCaptureLimit(captureLimit + RECORDS)}>Mostrar más capturas</button>
              )}
            </section>
          </div>
        );
      }}
    </Loaded>
  );
}

// Rendimiento

const FAMILIES: Record<string, string> = {
  frequency: "Frecuencia", elo: "Elo", poisson: "Poisson", dixon_coles: "Dixon-Coles", bayes: "Bayesiano dinámico",
  logistic: "Regresión logística", boosting: "Gradient boosting", ensemble: "Ensamble", naive_bayes: "Naive Bayes",
};
const EVENTS: Record<string, string> = {
  "over_1.5": "Más de 1.5", "over_2.5": "Más de 2.5", "over_3.5": "Más de 3.5", both_score: "Ambos anotan",
  "home_-1.5": "Local −1.5", "home_-0.5": "Local −0.5", "home_+0.5": "Local +0.5", "home_+1.5": "Local +1.5",
  exact_score: "Marcador exacto",
};
const MODELS: ModelKey[] = ["selected", "elo", "frequency"];

/** La conclusión sale del intervalo. Un valor negativo favorece al primer modelo. */
function verdict(d: Difference, first: string, second: string): string {
  const [low, high] = d.interval_dates;
  if (high < 0) return `${first} fue mejor`;
  return low > 0 ? `${second} fue mejor` : "No es concluyente";
}

function Intervals({ rows }: { rows: { name: string; d: Difference }[] }) {
  const limit = Math.max(...rows.flatMap(({ d }) => d.interval_dates.map(Math.abs))) * 1.1;
  const x = (v: number) => 50 + (v / limit) * 50;
  return (
    <div class="intervals" aria-hidden="true">
      {rows.map(({ name, d }) => (
        <div key={name}>
          <span>{name}</span>
          <div class="zero">
            <i style={{ left: `${x(d.interval_dates[0])}%`, width: `${x(d.interval_dates[1]) - x(d.interval_dates[0])}%` }} />
            <b style={{ left: `${x(d.mean)}%` }} />
          </div>
        </div>
      ))}
      <div><span /><div class="zero-label">0</div></div>
    </div>
  );
}

export function PerformancePage() {
  return (
    <Loaded source={useData<Performance | { available: false }>("/api/performance")}>
      {(r) => {
        if (!r.available) {
          return <div class="wrap page"><h1>Rendimiento</h1><p>Los informes de la validación y la prueba no están disponibles.</p></div>;
        }
        const chosen = FAMILIES[r.selected_family] ?? r.selected_family;
        const names: Record<ModelKey, string> = { selected: `${chosen} (elegido)`, elo: "Elo", frequency: "Frecuencia" };
        const comparisons = [
          { name: `${chosen} y Elo`, d: r.comparisons.selected_vs_elo, first: chosen, second: "Elo" },
          { name: `${chosen} y frecuencia`, d: r.comparisons.selected_vs_frequency, first: chosen, second: "La frecuencia" },
          { name: "Elo y frecuencia", d: r.comparisons.elo_vs_frequency, first: "Elo", second: "La frecuencia" },
        ];
        const seasons = Object.keys(r.matches.by_season);
        const worse = MODELS.filter((k) => r.models[k].log_loss > r.models[k].uncalibrated_log_loss);
        return (
          <div class="wrap page">
            <h1>Rendimiento</h1>
            <section class="result">
              <strong>{r.hypothesis.passed ? "El modelo superó la prueba" : "El modelo no superó la prueba"}</strong>
              <p>
                Hipótesis: {r.hypothesis.text.charAt(0).toLowerCase() + r.hypothesis.text.slice(1)}. El límite superior
                debía ser menor que cero y fue de {signed(r.hypothesis.upper_bound, 4)}. Comparación con el
                mercado: {r.market_comparison}. Esta prueba no indica si el modelo puede mejorarlo.
              </p>
            </section>
            <section class="block">
              <h2>Prueba única</h2>
              <p class="small">
                {plural(r.matches.total, "partido", "partidos")}, del {shortDay(r.matches.first_day)} al {shortDay(r.matches.last_day)}. La configuración se publicó antes, en el commit {r.commit.slice(0, 7)}.
                En log loss, RPS, Brier y ECE, menos es mejor.
              </p>
              <table>
                <thead><tr><th>Modelo</th><th>Log loss</th><th>Sin calibrar</th><th>RPS</th><th>Brier</th><th>Acierto</th><th>ECE</th></tr></thead>
                <tbody>{MODELS.map((k) => {
                  const m = r.models[k];
                  return (
                    <tr key={k}>
                      <td><span>{names[k]}<small>{m.configuration}</small></span></td>
                      <Cell label="Log loss">{m.log_loss.toFixed(4)}</Cell>
                      <Cell label="Sin calibrar">{m.uncalibrated_log_loss.toFixed(4)}</Cell>
                      <Cell label="RPS">{m.rps.toFixed(4)}</Cell><Cell label="Brier">{m.brier.toFixed(4)}</Cell>
                      <Cell label="Acierto">{percent(m.accuracy, 1)}</Cell><Cell label="ECE">{m.ece.toFixed(3)}</Cell>
                    </tr>
                  );
                })}</tbody>
              </table>
              {worse.length > 0 && (
                <p class="small">La calibración empeoró el log loss de: {worse.map((k) => names[k]).join(", ")}.</p>
              )}
            </section>
            <section class="block">
              <h2>Diferencias en la prueba</h2>
              <p class="small">
                Diferencia de log loss e intervalo del 95%. Un valor negativo favorece al primer modelo. Si el intervalo
                incluye el cero, el resultado no es concluyente.
              </p>
              <Intervals rows={comparisons} />
              <table>
                <thead><tr><th>Comparación</th><th>Diferencia</th><th>Intervalo</th><th>Resultado</th></tr></thead>
                <tbody>{comparisons.map((c) => (
                  <tr key={c.name}>
                    <td><span>{c.name}</span></td>
                    <Cell label="Diferencia">{signed(c.d.mean, 4)}</Cell>
                    <Cell label="Intervalo">{signed(c.d.interval_dates[0], 4)} a {signed(c.d.interval_dates[1], 4)}</Cell>
                    <Cell label="Resultado">{verdict(c.d, c.first, c.second)}</Cell>
                  </tr>
                ))}</tbody>
              </table>
            </section>
            <section class="block">
              <h2>Log loss por temporada</h2>
              <table>
                <thead><tr><th>Modelo</th>{seasons.map((s) => <th key={s}>{seasonName(s)}</th>)}</tr></thead>
                <tbody>{MODELS.map((k) => (
                  <tr key={k}><td><span>{names[k]}</span></td>{seasons.map((s) => (
                    <Cell key={s} label={seasonName(s)}>{r.models[k].by_season[s]!.log_loss.toFixed(4)}
                      <small>{plural(r.models[k].by_season[s]!.matches, "partido", "partidos")}</small></Cell>
                  ))}</tr>
                ))}</tbody>
              </table>
            </section>
            <section class="block">
              <h2>Mercados en la prueba</h2>
              <p class="small">Log loss de cada mercado. No se calcularon intervalos, así que las diferencias no demuestran cuál es mejor.</p>
              <table>
                <thead><tr><th>Mercado</th><th>{names.selected}</th><th>Elo</th><th>Frecuencia por mercado</th></tr></thead>
                <tbody>{Object.entries(EVENTS).map(([key, name]) => (
                  <tr key={key}><td><span>{name}</span></td>
                    {([["selected", names.selected], ["elo", "Elo"], ["historical_frequency", "Frecuencia por mercado"]] as const).map(([k, label]) => (
                      <Cell key={k} label={label}>{r.goals[k]![key]!.log_loss.toFixed(4)}</Cell>
                    ))}</tr>
                ))}</tbody>
              </table>
            </section>
            <section class="block">
              <h2>Validación</h2>
              <p class="small">
                {r.configurations} configuraciones y {plural(r.outer_matches, "partido externo", "partidos externos")}.
                La elección solo usó estos datos. No demuestran el rendimiento futuro.
              </p>
              <table>
                <thead><tr><th>Familia</th><th>Log loss</th><th>Sin la pandemia</th><th>RPS</th><th>Acierto</th></tr></thead>
                <tbody>{Object.entries(r.families).sort(([, a], [, b]) => a.log_loss - b.log_loss).map(([k, f]) => (
                  <tr key={k}>
                    <td><span>{FAMILIES[k] ?? k}{!f.selectable && <small>No podía elegirse</small>}
                      {k === r.selected_family && <small>Elegida</small>}</span></td>
                    <Cell label="Log loss">{f.log_loss.toFixed(4)}</Cell>
                    <Cell label="Sin la pandemia">{f.without_pandemic.toFixed(4)}</Cell>
                    <Cell label="RPS">{f.rps.toFixed(4)}</Cell><Cell label="Acierto">{percent(f.accuracy, 1)}</Cell>
                  </tr>
                ))}</tbody>
              </table>
              <h3>Cómo se eligió</h3>
              <ul class="facts">{r.steps.map((s) => (
                <li key={s.challenger}>
                  <span>{FAMILIES[s.challenger]} frente a {FAMILIES[s.incumbent]}
                    <small>Diferencia {signed(s.difference, 4)}, límite superior {signed(s.upper_bound, 5)}, mejor en {s.seasons_better} de 5 temporadas</small></span>
                  <b>{s.accepted ? "La reemplazó" : "No la reemplazó"}</b>
                </li>
              ))}</ul>
            </section>
          </div>
        );
      }}
    </Loaded>
  );
}

// Estado de los datos

const STEPS: Record<string, string> = {
  season: "Calendario y resultados", data: "Datos", model: "Modelo", captures: "Cuotas",
  forecasts: "Pronósticos", history: "Historial", schedule: "Próxima captura",
};
const PURPOSES: Record<string, string> = { decision: "Decisiones", reference: "Referencias", test: "Pruebas" };

export function DataPage() {
  return (
    <Loaded source={useData<Status>("/api/status")}>
      {(s) => (
        <div class="wrap page">
          <h1>Datos</h1>
          <section class="block">
            <h2>Actualización</h2>
            <p>
              {s.automation.last ? `La última revisión terminó el ${momentInMexico(s.automation.last)}.` : "Todavía no hay una actualización completa."}
              {" "}{s.automation.next_capture
                ? `La siguiente captura es el ${momentInMexico(s.automation.next_capture.start)} y se puede hacer hasta las ${inMexico(s.automation.next_capture.end)}.`
                : "No hay una próxima captura registrada."}
            </p>
            {Object.keys(s.automation.steps).length > 0 && (
              <table>
                <thead><tr><th>Paso</th><th>Último intento (México)</th><th>Estado</th></tr></thead>
                <tbody>{Object.entries(STEPS).filter(([k]) => s.automation.steps[k]).map(([k, name]) => {
                  const step = s.automation.steps[k]!;
                  return (
                    <tr key={k}><td><span>{name}</span></td>
                      <Cell label="Último intento (México)">{momentInMexico(step.at)}</Cell>
                      <Cell label="Estado">{step.ok ? "Correcto" : <>Error<small>{step.error}</small></>}
                        {!step.ok && <small>{step.last_ok ? `Funcionó por última vez el ${momentInMexico(step.last_ok)}` : "Todavía no ha funcionado"}</small>}</Cell></tr>
                  );
                })}</tbody>
              </table>
            )}
          </section>
          <section class="block">
            <h2>Modelo</h2>
            {s.model.ok ? (
              <p>
                {s.model.configuration}, versión {s.model.version}, con datos hasta el {shortDay(s.model.cutoff)}.
                {" "}{s.model.current ? "Incluye los últimos resultados confirmados que permite esa fecha." : "Faltan por incluir cambios en los resultados confirmados."}
                {s.model.pinned && " Se usa una versión anterior y no se actualizará automáticamente."}
              </p>
            ) : <p class="warning">{s.model.error}</p>}
          </section>
          <section class="block">
            <h2>Créditos de cuotas, {s.credits.month} (UTC)</h2>
            <p>
              Víspera ha usado o reservado {s.credits.spent} de {s.credits.project_limit}
              {" ("}{Object.entries(PURPOSES).map(([k, n]) => `${n.toLowerCase()}: ${s.credits.by_purpose[k] ?? 0}`).join(", ")}).
              {" "}{s.credits.account
                ? `En la última consulta, el ${momentInMexico(s.credits.account.seen_at)}, la cuenta compartida tenía ${s.credits.account.used} usados y ${s.credits.account.remaining} disponibles.`
                : "Todavía no se ha consultado el consumo de la cuenta."}
              {" "}Víspera no hace una consulta si la cuenta pasaría de {s.credits.account_limit} créditos usados.
            </p>
            {s.captures.problems.length > 0 && (
              <>
                <h3>Últimas capturas fallidas o perdidas</h3>
                <ul>{s.captures.problems.map((c) => <li key={c.target}>{targetName(c.target)}: {c.reason}</li>)}</ul>
              </>
            )}
          </section>
          <section class="block">
            <h2>Temporada {s.season.label}</h2>
            <p>
              {plural(s.season.results, "resultado confirmado", "resultados confirmados")} por al menos dos
              fuentes, {s.season.pending.length} sin confirmar
              y {plural(s.season.fixtures, "partido sin terminar", "partidos sin terminar")}.
            </p>
            {s.season.pending.length > 0 && (
              <ul>{s.season.pending.map((p) => (
                <li key={p.home.id + p.away.id}>{shortDay(p.day)}, {p.home.name} - {p.away.name}: {p.reason}</li>
              ))}</ul>
            )}
            <table>
              <thead><tr><th>Fuente</th><th>Última descarga (México)</th></tr></thead>
              <tbody>{Object.entries(s.sources).map(([name, o]) => (
                <tr key={name}><td><span>{name === "wikipedia" ? "Wikipedia" : name}</span></td>
                  <Cell label="Última descarga (México)">{momentInMexico(o.fetched_at)}</Cell></tr>
              ))}</tbody>
            </table>
          </section>
          <section class="block">
            <h2>Datos históricos</h2>
            <p>
              {plural(s.history.counts.dev, "partido", "partidos")} de desarrollo
              y {plural(s.history.counts.sealed, "partido posterior", "partidos posteriores")} al 1 de agosto de 2024.
              {" "}{plural(s.history.totals.rejected, "rechazado", "rechazados")}
              {" y "}{plural(s.history.totals.conflicts, "conflicto registrado", "conflictos registrados")}.
            </p>
            <p class="small">Versión histórica {s.history.version}. Versión en vivo {s.data_version}.</p>
          </section>
        </div>
      )}
    </Loaded>
  );
}
