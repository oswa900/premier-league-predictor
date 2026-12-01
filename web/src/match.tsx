// Página de un partido y partes que también usa el simulador.

import { useState } from "preact/hooks";
import type { CaptureView, MatchDetail, MarketViews, Option, Prediction, Team } from "./api";
import {
  GROUPS, bookName, dayInMexico, inLondon, inMexico, longDay, minimum, momentInMexico, odds, optionName, percent,
  points, shortDay, shortMoment, signedPercent,
} from "./format";
import { Cell, Loaded, RecentList, marketReason, useData } from "./ui";

const KINDS = ["home", "draw", "away"] as const;

function Outcomes({ p, market, home, away }: {
  p: Prediction; market: MarketViews | null; home: Team; away: Team;
}) {
  const reference = market?.h2h?.probabilities ?? null;
  const values = reference ?? p.frequency;
  const name = reference ? "Mercado" : "Frecuencia";
  return (
    <section class="block w7">
      <h2>Resultado</h2>
      <p class="small">
        El punto es la probabilidad del modelo y la banda es su incertidumbre ({percent(p.level)}). El triángulo
        es {reference
          ? `el mercado sin margen, según ${market!.h2h!.books} casas`
          : "la frecuencia histórica de la Premier, porque no hay suficientes cuotas para comparar"}.
      </p>
      {KINDS.map((kind, i) => {
        const o = p.options.find((x) => x.key === `h2h:${kind}`)!;
        return (
          <div key={kind} class={`range c-${kind}`}>
            <span class="name">{kind === "home" ? home.name : kind === "away" ? away.name : "Empate"}</span>
            <div class="track" aria-hidden="true">
              <i style={{ left: `${o.low * 100}%`, width: `${(o.high - o.low) * 100}%` }} />
              <u style={{ left: `${values[i]! * 100}%` }} /><b style={{ left: `${p.outcomes[i]! * 100}%` }} />
            </div>
            <span class="val">{percent(p.outcomes[i]!)}
              <small>{percent(o.low)} a {percent(o.high)}</small><small>{name} {percent(values[i]!)}</small></span>
          </div>
        );
      })}
      <div class="axis" aria-hidden="true"><span>0%</span><span>50%</span><span>100%</span></div>
      <p class="small">
        La incertidumbre muestra cuánto cambia el modelo al usar otros partidos. No mide el azar del partido ni otros
        errores del modelo.
      </p>
    </section>
  );
}

function Scores({ p, home, away }: { p: Prediction; home: Team; away: Team }) {
  const best = p.best_score;
  return (
    <section class="block w5">
      <h2>Marcador exacto</h2>
      <p class="small">Probabilidad (%). Filas: goles de {home.name}. Columnas: goles de {away.name}.</p>
      <table class="scores">
        <thead><tr><th scope="col"><span class="hidden">Goles</span></th>
          {p.scores[0]!.map((_, a) => <th key={a} scope="col">{a}</th>)}</tr></thead>
        <tbody>{p.scores.map((row, h) => (
          <tr key={h}><th scope="row">{h}</th>{row.map((x, a) => (
            <td key={a} class={h === best.home && a === best.away ? "best" : ""}
              title={`${home.name} ${h}, ${away.name} ${a}: ${percent(x, 1)}`}
              style={{ "--heat": (0.05 + 0.45 * (x / best.probability)).toFixed(3) }}>{(x * 100).toFixed(1)}</td>
          ))}</tr>
        ))}</tbody>
      </table>
      <p class="small">
        El más probable es {best.home}-{best.away}, con {percent(best.probability, 1)}. Goles esperados:
        {" "}{p.expected_goals[0].toFixed(2)} y {p.expected_goals[1].toFixed(2)}.
      </p>
    </section>
  );
}

export function OptionTable({ options, home, away }: { options: Option[]; home: Team; away: Team }) {
  const priced = options.some((o) => o.price);
  return (
    <section class="block w12">
      <h2>Mercados</h2>
      <p class="small">
        La cuota mínima incluye un margen de seguridad y no es una recomendación. Una opción probable no siempre tiene
        valor. Todas las opciones tienen el estado <b>Sin evidencia</b>.
        {priced
          ? " El valor esperado usa la cuota mostrada y es una simulación. Que aparezca una casa no significa que puedas apostar ahí."
          : " No hay cuotas guardadas de la casa que se muestra, así que no se puede calcular el valor esperado."}
      </p>
      {GROUPS.map(([market, title]) => {
        const rows = options.filter((o) => o.market === market);
        return rows.length > 0 && (
          <div class="group" key={market}>
            <h3>{title}</h3>
            <table>
              <thead><tr>
                <th>Opción</th><th>Probabilidad</th><th>Cuota justa</th><th>Cuota mínima</th>
                <th>Cuota mostrada</th><th>Valor esperado</th>
              </tr></thead>
              <tbody>{rows.map((o) => (
                <tr key={o.key}>
                  <td><span>{optionName(o, home, away)}</span></td>
                  <Cell label="Probabilidad">{percent(o.probability)}
                    <small>{percent(o.low)} a {percent(o.high)}</small>
                    {o.returned > 0 && (
                      <small>Se gana {percent(o.won)}, se devuelve {percent(o.returned)} y se pierde {percent(o.lost)}</small>
                    )}</Cell>
                  <Cell label="Cuota justa">{odds(o.fair_odds)}</Cell>
                  <Cell label="Cuota mínima">{minimum(o.minimum_odds)}</Cell>
                  <Cell label="Cuota mostrada">{o.price
                    ? <>{odds(o.price.odds)}<small>{bookName(o.price.book)}, {shortMoment(o.price.updated)}</small></>
                    : "Sin cuota"}</Cell>
                  <Cell label="Valor esperado">{o.value !== null
                    ? <>{signedPercent(o.value)}{o.simulated && <small>Valor simulado</small>}</>
                    : o.price ? "Cuota antigua" : "Sin cuota"}</Cell>
                </tr>
              ))}</tbody>
            </table>
            {rows.some((o) => o.returned > 0) && (
              <p class="small">
                En las líneas con devolución, la probabilidad compara la parte ganada con la perdida y no cuenta la
                parte devuelta.
              </p>
            )}
          </div>
        );
      })}
    </section>
  );
}

function Factors({ p, home }: { p: Prediction; home: Team }) {
  const names = { strength: "Diferencia de fuerza entre los equipos", home: "Jugar en casa" };
  return (
    <section class="block w5">
      <h2>Datos que influyen</h2>
      <p class="small">
        Cuánto cambia la probabilidad de que gane {home.name}, frente al mismo cálculo sin ese dato. Son asociaciones,
        no causas, y no se deben sumar.
      </p>
      <ul class="facts">
        {p.factors.map((f) => <li key={f.id}><span>{names[f.id]}</span><b>{points(f.change)}</b></li>)}
      </ul>
    </section>
  );
}

export function PredictionBlocks({ p, market, home, away }: {
  p: Prediction; market: MarketViews | null; home: Team; away: Team;
}) {
  return (
    <>
      <Outcomes p={p} market={market} home={home} away={away} />
      <Scores p={p} home={home} away={away} />
      <OptionTable options={p.options} home={home} away={away} />
      <Factors p={p} home={home} />
    </>
  );
}

const W = 560;
const H = 220;
const LEFT = 46;
const RIGHT = W - 26;
const TOP = 30;
const BOTTOM = H - 38;

function OddsChart({ captures, home, away }: { captures: CaptureView[]; home: Team; away: Team }) {
  const [side, setSide] = useState(0);
  const names = [home.name, "Empate", away.name];
  const series = captures.flatMap((c) => {
    const q = c.quotes.find((x) => x.market === "h2h");
    return q ? [{ at: c.received, purpose: c.purpose, odds: q.prices[side]!, book: c.book }] : [];
  });
  if (captures.length === 0) {
    return (
      <section class="block w7">
        <h2>Evolución de las cuotas</h2>
        <p>Todavía no se han capturado cuotas de este partido.</p>
      </section>
    );
  }
  const picker = (
    <label class="field">Opción
      <select id="odds-side" value={side} onChange={(e) => setSide(Number(e.currentTarget.value))}>
        {names.map((n, i) => <option key={i} value={i}>{n}</option>)}
      </select>
    </label>
  );
  if (series.length === 0) {
    return (
      <section class="block w7">
        <h2>Evolución de las cuotas</h2>
        <p>Las capturas de este partido no incluyen cuotas 1X2 válidas de la casa que se muestra.</p>
      </section>
    );
  }
  const times = series.map((s) => Date.parse(s.at));
  const first = Math.min(...times);
  const last = Math.max(...times);
  const values = series.map((s) => s.odds);
  const spread = Math.max(Math.max(...values) - Math.min(...values), 0.1);
  const low = Math.min(...values) - spread * 0.35;
  const high = Math.max(...values) + spread * 0.35;
  const x = (t: number) => (first === last ? (LEFT + RIGHT) / 2 : LEFT + 24 + ((t - first) / (last - first)) * (RIGHT - LEFT - 48));
  const y = (v: number) => BOTTOM - ((v - low) / (high - low)) * (BOTTOM - TOP);
  const path = series.map((s, i) => (i ? `H${x(times[i]!)}V${y(s.odds)}` : `M${x(times[0]!)} ${y(s.odds)}`)).join("");
  // Solo se etiquetan los extremos. Todos los valores están en la tabla.
  const labelled = new Set([0, series.length - 1]);
  return (
    <section class="block w7">
      <h2>Evolución de las cuotas</h2>
      <p class="small">
        Cada punto es una captura de {bookName(series[0]!.book)}. La línea mantiene el último precio y no muestra los
        cambios entre capturas.
      </p>
      {picker}
      <svg class={`chart c-${KINDS[side]}`} viewBox={`0 0 ${W} ${H}`} role="img"
        aria-label={`Cuotas capturadas de ${names[side]}. Los valores están en la tabla siguiente.`}>
        {[0.15, 0.5, 0.85].map((f) => {
          const v = low + f * (high - low);
          return (
            <g key={f}>
              <line x1={LEFT} x2={RIGHT} y1={y(v)} y2={y(v)} class="rule" />
              <text x={LEFT - 8} y={y(v) + 4} text-anchor="end">{odds(v)}</text>
            </g>
          );
        })}
        <path d={path} class="step" />
        {series.map((s, i) => {
          const down = i > 0 && s.odds < series[i - 1]!.odds;
          const anchor = series.length === 1 ? "middle" : i === 0 ? "start" : "end";
          return (
            <g key={s.at}>
              <circle cx={x(times[i]!)} cy={y(s.odds)} r="5"><title>{shortMoment(s.at)}: {odds(s.odds)}</title></circle>
              {labelled.has(i) && (
                <>
                  <text class="value" x={x(times[i]!)} y={y(s.odds) + (down ? 22 : -12)} text-anchor="middle">{odds(s.odds)}</text>
                  <text x={x(times[i]!)} y={H - 10} text-anchor={anchor}>{shortMoment(s.at)}</text>
                </>
              )}
            </g>
          );
        })}
      </svg>
      <details>
        <summary>Ver las cuotas en una tabla</summary>
        <table>
          <thead><tr><th>Captura (México)</th><th>Tipo</th><th>Cuota</th></tr></thead>
          <tbody>{series.map((s) => (
            <tr key={s.at}>
              <td><span>{momentInMexico(s.at)}</span></td>
              <Cell label="Tipo">{s.purpose === "decision" ? "Antes del cierre" : "Antes de un partido"}</Cell>
              <Cell label="Cuota">{odds(s.odds)}</Cell>
            </tr>
          ))}</tbody>
        </table>
      </details>
    </section>
  );
}

function stateText(m: MatchDetail): string {
  if (m.state === "saved") return `Pronóstico guardado el ${momentInMexico(m.saved_at!)}. Ya no cambia.`;
  if (m.state === "preview") return `Es una vista previa: puede cambiar hasta el cierre, el ${momentInMexico(m.decision)}.`;
  return `No se guardó un pronóstico antes del cierre, el ${momentInMexico(m.decision)}. No se calcula después.`;
}

export function MatchPage({ id }: { id: string }) {
  return (
    <Loaded source={useData<MatchDetail>(`/api/matches/${encodeURIComponent(id)}`)}>
      {(m) => (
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
              <div><p>{marketReason(m.markets)} Los pronósticos son informativos.</p><p class="small">{stateText(m)}</p></div>
            </section>
            {m.problems.length > 0 && (
              <section class="block w12 warning">
                <h2>{m.state === "saved" ? "Datos que faltaban al guardarlo" : "Faltan datos"}</h2>
                <ul>{m.problems.map((x) => <li key={x}>{x}</li>)}</ul>
              </section>
            )}
            {m.prediction && <PredictionBlocks p={m.prediction} market={m.market} home={m.home} away={m.away} />}
            <OddsChart captures={m.captures} home={m.home} away={m.away} />
            <section class="block w6"><h2>Últimos partidos de {m.home.name}</h2><RecentList items={m.recent.home} /></section>
            <section class="block w6"><h2>Últimos partidos de {m.away.name}</h2><RecentList items={m.recent.away} /></section>
            {m.prediction && (
              <p class="block w12 small">
                Modelo {m.prediction.model}, versión {m.prediction.version}, con datos hasta
                el {shortDay(m.prediction.cutoff)}. Se calcula con resultados de partidos ya jugados, sin usar las
                cuotas. Es un piloto y no cuenta como evidencia. Todas las probabilidades salen de la misma matriz de
                marcadores.
              </p>
            )}
          </div>
        </>
      )}
    </Loaded>
  );
}
