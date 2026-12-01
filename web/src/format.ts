// Fechas, horas y porcentajes.

import type { Triple } from "./api";

const MEXICO = "America/Mexico_City";
const LONDON = "Europe/London";

const time = (zone: string) =>
  new Intl.DateTimeFormat("es-MX", { timeZone: zone, hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const mexicoTime = time(MEXICO);
const londonTime = time(LONDON);
const mexicoDay = new Intl.DateTimeFormat("es-MX", { timeZone: MEXICO, weekday: "long", day: "numeric", month: "long" });
const mexicoDate = new Intl.DateTimeFormat("es-MX", { timeZone: MEXICO, day: "numeric", month: "short", year: "numeric" });
// Las fechas sin hora (AAAA-MM-DD) ya son fechas de Londres. Se leen en UTC para que no cambien de día.
const plain = (options: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat("es-MX", { timeZone: "UTC", ...options });
const long = plain({ weekday: "long", day: "numeric", month: "long" });
const weekday = plain({ weekday: "short" });
const short = plain({ day: "numeric", month: "short", year: "numeric" });

const capital = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);
const utcDay = (day: string) => new Date(`${day}T00:00:00Z`);

export const inMexico = (iso: string) => mexicoTime.format(new Date(iso));
export const inLondon = (iso: string) => londonTime.format(new Date(iso));
export const dayInMexico = (iso: string) => mexicoDay.format(new Date(iso)).replace(",", "");
export const momentInMexico = (iso: string) => `${mexicoDate.format(new Date(iso))}, ${inMexico(iso)}`;
export const longDay = (day: string) => capital(long.format(utcDay(day)).replace(",", ""));
export const shortDay = (day: string) => short.format(utcDay(day));
export const tabDay = (day: string) =>
  `${capital(weekday.format(utcDay(day)).replace(".", ""))} ${utcDay(day).getUTCDate()}`;

/** Redondea tres probabilidades para que sus porcentajes siempre sumen 100. */
export function percents(values: Triple): Triple {
  const exact = values.map((v) => v * 100);
  const out = exact.map(Math.floor);
  const missing = 100 - out.reduce((a, b) => a + b, 0);
  const byRemainder = [0, 1, 2].sort((a, b) => (exact[b]! % 1) - (exact[a]! % 1));
  for (const i of byRemainder.slice(0, missing)) out[i]! += 1;
  return out as Triple;
}

export function points(difference: number): string {
  const value = Math.round(difference * 100);
  if (value === 0) return "Sin cambio";
  return `${value > 0 ? "+" : "−"}${Math.abs(value)} ${Math.abs(value) === 1 ? "punto" : "puntos"}`;
}

export const plural = (n: number, one: string, many: string) => `${n.toLocaleString("es-MX")} ${n === 1 ? one : many}`;
