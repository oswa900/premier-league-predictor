import { render } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import "./styles.css";
import { load, send } from "./api";
import type { UpdateStatus } from "./api";
import { MatchPage } from "./match";
import {
  CalendarPage, DataPage, ForecastsPage, HistoryPage, HomePage, PerformancePage, SimulatorPage, TablePage, TeamPage,
  TeamsPage,
} from "./pages";
import { UPDATED, errorText } from "./ui";

const PAGES = [
  ["partidos", "Partidos"], ["calendario", "Calendario"], ["pronosticos", "Pronósticos"], ["tabla", "Tabla"],
  ["equipos", "Equipos"], ["simulador", "Simulador"], ["historial", "Historial"], ["rendimiento", "Rendimiento"],
  ["datos", "Datos"],
] as const;
/** Páginas de detalle y la sección a la que pertenecen. */
const PARENTS: Record<string, string> = { partido: "partidos", equipo: "equipos" };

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

function UpdateButton() {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const start = async () => {
    setBusy(true);
    setMessage("Actualizando los datos…");
    try {
      await send("/api/update", {});
      let status: UpdateStatus;
      do {
        await new Promise((done) => setTimeout(done, 1000));
        status = await load<UpdateStatus>("/api/update");
      } while (status.running);
      // Puede haber fallado solo un paso. La página Datos muestra todos.
      setMessage(status.error ?? "La actualización terminó. La página Datos muestra el resultado de cada paso.");
      dispatchEvent(new Event(UPDATED));
    } catch (e) {
      setMessage(errorText(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <button type="button" onClick={start} disabled={busy}>{busy ? "Actualizando…" : "Actualizar"}</button>
      <p class={message ? "toast" : "hidden"} role="status">
        <span>{message}</span>
        {message && !busy && <button type="button" onClick={() => setMessage("")}>Cerrar</button>}
      </p>
    </>
  );
}

function App() {
  const [page, arg] = useRoute();
  const main = useRef<HTMLElement>(null);
  const first = useRef(true);
  const place = page in PARENTS ? `${page}/${arg}` : page;
  const section = PARENTS[page] ?? page;
  const nav = useRef<HTMLElement>(null);
  useEffect(() => {
    const title = PAGES.find(([id]) => id === section)?.[1];
    document.title = title ? `${title} | Víspera` : "Víspera";
    // En celular, la sección actual debe quedar a la vista dentro del menú.
    const current = nav.current?.querySelector<HTMLElement>("[aria-current]");
    if (current && nav.current) nav.current.scrollLeft = current.offsetLeft - nav.current.offsetLeft - 16;
    // Al cambiar de página, el foco pasa al contenido. Cambiar de día no mueve la pantalla.
    if (first.current) { first.current = false; return; }
    scrollTo(0, 0);
    main.current?.focus({ preventScroll: true });
  }, [place]);
  const content = () => {
    switch (page) {
      case "partidos": return <HomePage selected={arg} />;
      case "partido": return <MatchPage key={arg} id={arg} />;
      case "calendario": return <CalendarPage />;
      case "pronosticos": return <ForecastsPage />;
      case "tabla": return <TablePage />;
      case "equipos": return <TeamsPage />;
      case "equipo": return <TeamPage key={arg} id={arg} />;
      case "simulador": return <SimulatorPage />;
      case "historial": return <HistoryPage />;
      case "rendimiento": return <PerformancePage />;
      case "datos": return <DataPage />;
      default: return <div class="wrap page"><h1>Esta página no existe</h1><p><a href="#partidos">Ver los partidos</a></p></div>;
    }
  };
  return (
    <>
      <a class="skip" href="#contenido" onClick={(e) => { e.preventDefault(); main.current?.focus(); }}>Ir al contenido</a>
      <header class="top"><div class="wrap">
        <a class="mark" href="#partidos">Víspera</a>
        <nav ref={nav} aria-label="Secciones">{PAGES.map(([id, name]) => (
          <a key={id} href={`#${id}`} aria-current={id === section ? "page" : undefined}>{name}</a>
        ))}</nav>
        <div class="actions"><UpdateButton /><ThemeButton /></div>
      </div></header>
      <main ref={main} id="contenido" tabIndex={-1}>{content()}</main>
      <footer><div class="wrap small">
        <strong>Solo para mayores de 18 años.</strong>
        <p>Las probabilidades son estimaciones y no garantizan aciertos ni ganancias. Apostar puede hacerte perder dinero. Si deja de ser un juego, busca ayuda.</p>
        <p>Football data provided by the Football-Data.org API. Resultados comprobados con <a href="https://en.wikipedia.org/wiki/2026%E2%80%9327_Premier_League" rel="noreferrer">Wikipedia</a> (<a href="https://creativecommons.org/licenses/by-sa/4.0/" rel="noreferrer">CC BY-SA 4.0</a>). Datos históricos de <a href="https://github.com/openfootball/england" rel="noreferrer">openfootball</a> (CC0), comprobados con Wikipedia y <a href="https://doi.org/10.5281/zenodo.23348754" rel="noreferrer">football-charts</a> (<a href="https://creativecommons.org/licenses/by/4.0/" rel="noreferrer">CC BY 4.0</a>). Cuotas de <a href="https://the-odds-api.com/" rel="noreferrer">The Odds API</a>.</p>
        <p>Proyecto independiente, sin relación con la Premier League ni con los clubes.</p>
      </div></footer>
    </>
  );
}

render(<App />, document.getElementById("app")!);
