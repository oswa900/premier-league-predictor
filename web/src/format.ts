// Fechas, horas, porcentajes y nombres de las opciones.

import type { MarketKey, Option, Team } from "./api";

const MEXICO = "America/Mexico_City";
const LONDON = "Europe/London";

const time = (zone: string) =>
  new Intl.DateTimeFormat("es-MX", { timeZone: zone, hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const mexicoTime = time(MEXICO);
const londonTime = time(LONDON);
const mexicoDay = new Intl.DateTimeFormat("es-MX", { timeZone: MEXICO, weekday: "long", day: "numeric", month: "long" });
const mexicoDate = new Intl.DateTimeFormat("es-MX", { timeZone: MEXICO, day: "numeric", month: "short", year: "numeric" });
const mexicoShort = new Intl.DateTimeFormat("es-MX", { timeZone: MEXICO, day: "numeric", month: "short" });
// Las fechas sin hora (AAAA-MM-DD) ya son fechas de Londres. Se leen en UTC para que no cambien de día.
const plain = (options: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat("es-MX", { timeZone: "UTC", ...options });
const long = plain({ weekday: "long", day: "numeric", month: "long" });
const weekday = plain({ weekday: "short" });
const short = plain({ day: "numeric", month: "short", year: "numeric" });
const month = plain({ month: "long", year: "numeric" });

export const capital = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);
const utcDay = (day: string) => new Date(`${day}T00:00:00Z`);

export const inMexico = (iso: string) => mexicoTime.format(new Date(iso));
export const inLondon = (iso: string) => londonTime.format(new Date(iso));
export const dayInMexico = (iso: string) => mexicoDay.format(new Date(iso)).replace(",", "");
export const momentInMexico = (iso: string) => `${mexicoDate.format(new Date(iso))}, ${inMexico(iso)}`;
export const shortMoment = (iso: string) => `${mexicoShort.format(new Date(iso))}, ${inMexico(iso)}`;
export const longDay = (day: string) => capital(long.format(utcDay(day)).replace(",", ""));
export const shortDay = (day: string) => short.format(utcDay(day));
export const monthName = (day: string) => capital(month.format(utcDay(day)));
export const tabDay = (day: string) =>
  `${capital(weekday.format(utcDay(day)).replace(".", ""))} ${utcDay(day).getUTCDate()}`;

/** Una misma probabilidad siempre se redondea igual. Por eso, tres opciones pueden sumar 99 o 101. */
export const percent = (x: number, digits = 0) => `${(x * 100).toFixed(digits)}%`;
export const odds = (x: number) => x.toFixed(2);

/** La cuota mínima se redondea hacia arriba: hacia abajo, ya no cumpliría el margen. */
export const minimum = (x: number) => (Math.ceil(x * 100 - 1e-9) / 100).toFixed(2);

export function signed(x: number, digits: number): string {
  const text = Math.abs(x).toFixed(digits);
  return Number(text) === 0 ? text : `${x > 0 ? "+" : "−"}${text}`;
}

export const signedPercent = (x: number) => `${signed(x * 100, 1)}%`;

/** Las líneas pueden tener cuartos de gol: 2.25 no debe mostrarse como 2.3. */
export function lineText(line: number, withSign: boolean): string {
  const text = String(Math.abs(line));
  return line < 0 ? `−${text}` : withSign && line > 0 ? `+${text}` : text;
}

export function points(difference: number): string {
  const value = Math.round(difference * 100);
  if (value === 0) return "Menos de 1 punto";
  return `${value > 0 ? "+" : "−"}${Math.abs(value)} ${Math.abs(value) === 1 ? "punto" : "puntos"}`;
}

export const plural = (n: number, one: string, many: string) => `${n.toLocaleString("es-MX")} ${n === 1 ? one : many}`;

export const seasonName = (start: string) => `${start}-${String((Number(start) + 1) % 100).padStart(2, "0")}`;

const BOOKS: Record<string, string> = { pinnacle: "Pinnacle" };
export const bookName = (key: string) => BOOKS[key] ?? key;

export const GROUPS: [Option["market"], string][] = [
  ["h2h", "Resultado 1X2"], ["totals", "Más/menos goles"], ["spreads", "Hándicap asiático"],
  ["double_chance", "Doble oportunidad"], ["both_score", "Ambos anotan"],
];
export const groupName = (market: Option["market"]) => GROUPS.find(([id]) => id === market)![1];

export function optionName(o: Pick<Option, "market" | "selection" | "line">, home: Team, away: Team): string {
  switch (o.market) {
    case "h2h":
      return o.selection === "draw" ? "Empate" : `Gana ${o.selection === "home" ? home.name : away.name}`;
    case "double_chance":
      return o.selection === "home_draw" ? `${home.name} o empate`
        : o.selection === "draw_away" ? `${away.name} o empate` : `${home.name} o ${away.name}`;
    case "totals":
      return `${o.selection === "over" ? "Más" : "Menos"} de ${lineText(o.line!, false)}`;
    case "spreads":
      return `${o.selection === "home" ? home.name : away.name} ${lineText(o.line!, true)}`;
    case "both_score":
      return `Ambos anotan: ${o.selection === "yes" ? "sí" : "no"}`;
  }
}

export const quoteSides: Record<MarketKey, string[]> = {
  h2h: ["home", "draw", "away"], totals: ["over", "under"], spreads: ["home", "away"],
};

export function targetName(target: string): string {
  const [purpose, ...rest] = target.split(":");
  const value = rest.join(":");
  return purpose === "decision" ? `Decisión para el ${shortDay(value)}` : `Referencia del partido del ${shortMoment(value)}`;
}
