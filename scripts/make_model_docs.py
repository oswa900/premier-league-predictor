"""Crea docs/modelos.md con las cifras de los informes. Así no se copian a mano.

Uso:
    python scripts/make_model_docs.py          crea el documento
    python scripts/make_model_docs.py --check  comprueba que coincida con los informes
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "docs" / "modelos.md"

FAMILIES = {
    "frequency": "Frecuencia", "elo": "Elo", "poisson": "Poisson", "dixon_coles": "Dixon-Coles",
    "bayes": "Bayesiano dinámico", "logistic": "Regresión logística", "boosting": "Gradient boosting",
    "ensemble": "Ensamble", "naive_bayes": "Naive Bayes (solo referencia)",
}
GROUPS = {"form": "Forma", "venue": "Localía reciente", "rest": "Descanso", "promoted": "Ascensos",
          "manager": "Cambios de técnico"}
EVENTS = {"over_1.5": "Más de 1.5", "over_2.5": "Más de 2.5", "over_3.5": "Más de 3.5", "both_score": "Ambos anotan",
          "home_-1.5": "Local −1.5", "home_-0.5": "Local −0.5", "home_+0.5": "Local +0.5", "home_+1.5": "Local +1.5",
          "exact_score": "Marcador exacto"}
NAMES = {"selected": "Poisson (elegido)", "elo": "Elo", "frequency": "Frecuencia"}


def read(name: str) -> dict[str, Any]:
    return json.loads((ROOT / "reports" / name).read_text(encoding="utf-8"))


def num(x: float, digits: int = 4) -> str:
    return f"{x:.{digits}f}"


def signed(x: float) -> str:
    return f"{'+' if x >= 0 else '−'}{abs(x):.4f}"


def span(values: list[float]) -> str:
    return f"{signed(values[0])} a {signed(values[1])}"


def pct(x: float) -> str:
    return f"{100 * x:.1f}%"


def table(head: list[str], rows: list[list[str]]) -> str:
    line = "|" + "|".join(["---"] + ["---:"] * (len(head) - 1)) + "|"
    return "\n".join(["| " + " | ".join(head) + " |", line, *("| " + " | ".join(r) + " |" for r in rows)])


def family_rows(results: dict[str, Any]) -> list[list[str]]:
    rows = []
    for key, name in FAMILIES.items():
        f = results["families"].get(key)
        if f is None:
            rows.append([name] + ["No compitió"] + [""] * 6)
            continue
        m = f["metrics"]
        rows.append([name, num(m["log_loss"]), num(m["rps"]), num(m["brier"]), pct(m["accuracy"]), num(m["ece"], 3),
                     num(m["pandemic"]["log_loss"]), num(m["without_pandemic"]["log_loss"])])
    return rows


def configuration_rows(results: dict[str, Any]) -> list[list[str]]:
    rows = []
    for c in results["configurations"]:
        if c["status"] != "ok":
            rows.append([f"`{c['id']}`", f"Falló: {c['reason']}"] + [""] * 6)
            continue
        rows.append([f"`{c['id']}`", num(c["uncalibrated_log_loss"]), num(c["outer"]["log_loss"]),
                     *(num(v, 3) for v in c["by_season"].values())])
    return rows


def step_rows(results: dict[str, Any]) -> list[list[str]]:
    return [[
        f"{FAMILIES[s['challenger']]} y {FAMILIES[s['incumbent']]}", signed(s["difference"]),
        f"{s['seasons_better']} de 5", f"{'+' if s['upper_bound'] >= 0 else '−'}{abs(s['upper_bound']):.5f}",
        num(s["reality_check_p"]), "**Reemplaza**" if s["accepted"] else "No",
    ] for s in results["selection"]["steps"]]


def group_rows(results: dict[str, Any]) -> list[list[str]]:
    return [[
        GROUPS[g["added"][0]] if len(g["added"]) == 1 else "Todos", str(g["c"]), signed(g["mean"]),
        span(g["interval_dates"]), span(g["interval_weeks"]),
    ] for g in results["feature_groups"]]


def removed_rows(results: dict[str, Any]) -> list[list[str]]:
    rows = []
    for c in results["configurations"]:
        removed = c.get("removed_features") or {}
        names = sorted({n for values in removed.values() for n in values})
        if names:
            seasons = ", ".join(sorted(removed))
            rows.append([f"`{c['id']}`", ", ".join(f"`{n}`" for n in names), seasons])
    return rows


def test_rows(results: dict[str, Any]) -> list[list[str]]:
    rows = []
    for key in ("elo", "selected", "frequency"):
        m = results["models"][key]
        x = m["metrics"]
        rows.append([NAMES[key], num(x["log_loss"]), num(m["uncalibrated_log_loss"]), num(x["rps"]), num(x["brier"]),
                     pct(x["accuracy"]), num(x["ece"], 3)])
    return rows


def season_rows(results: dict[str, Any]) -> list[list[str]]:
    rows = []
    for key in ("elo", "selected", "frequency"):
        seasons = results["models"][key]["metrics"]["by_season"]
        rows.append([NAMES[key], *(num(v["log_loss"]) for v in seasons.values())])
    return rows


def comparison_rows(results: dict[str, Any]) -> list[list[str]]:
    c = results["comparisons"]
    names = {"selected_vs_elo": "Poisson y Elo", "selected_vs_frequency": "Poisson y frecuencia",
             "elo_vs_frequency": "Elo y frecuencia"}
    return [[names[k], signed(c[k]["mean"]), span(c[k]["interval_dates"]), span(c[k]["interval_weeks"])]
            for k in names]


def goal_rows(goals: dict[str, Any], models: list[str]) -> list[list[str]]:
    return [[name, *(num(goals[m][key]["log_loss"]) for m in models)] for key, name in EVENTS.items()]


def line_rows(results: dict[str, Any]) -> list[list[str]]:
    names = {"home": "Local", "draw": "Empate", "away": "Visitante"}
    rows = []
    for key in ("elo", "selected"):
        for side, values in results["models"][key]["metrics"]["calibration_line"].items():
            rows.append([f"{NAMES[key]}: {names[side]}", num(values["intercept"], 3).replace("-", "−"),
                         num(values["slope"], 3)])
    return rows


def build() -> str:
    validation, test = read("validation.json"), read("test.json")
    v, t = validation["results"], test["results"]
    h, b, matches = t["hypothesis"], v["bayes_check"], t["matches"]
    selected, elo = v["families"][v["selection"]["family"]]["metrics"], v["families"]["elo"]["metrics"]
    final = v["selection"]
    years = list(v["families"]["elo"]["metrics"]["by_season"])
    labels = [f"{y}-{(int(y) + 1) % 100:02d}" for y in years]
    test_labels = [f"{y}-{(int(y) + 1) % 100:02d} ({n})" for y, n in matches["by_season"].items()]
    drop = {k: t["models"][k]["metrics"]["log_loss"] - m["log_loss"] for k, m in (
        ("selected", selected), ("elo", elo), ("frequency", v["families"]["frequency"]["metrics"]))}
    # El texto solo es válido para este resultado. Si cambia, hay que revisarlo antes de crear el documento.
    c = t["comparisons"]
    assert final["configuration"]["id"] == "poisson-h365" and not h["passed"]
    assert c["selected_vs_elo"]["interval_dates"][0] < 0 < c["selected_vs_elo"]["interval_dates"][1]
    assert c["selected_vs_frequency"]["interval_dates"][1] < 0 and c["elo_vs_frequency"]["interval_dates"][1] < 0
    assert all(m["uncalibrated_log_loss"] < m["metrics"]["log_loss"] for m in t["models"].values())
    assert all(g["interval_dates"][0] < 0 < g["interval_dates"][1] for g in v["feature_groups"])
    assert not v["excluded_families"] and all(x["status"] == "ok" for x in v["configurations"])
    assert all(x["not_converged"] == 0 for x in v["configurations"])
    assert all(m["not_converged"] == 0 for m in t["models"].values()) and not final["grid_edges"]

    return f"""# Modelos y resultados

<!-- Creado con scripts/make_model_docs.py. No cambies las cifras a mano. -->

- [Conclusión](#conclusión)
- [Prueba de resultados](#prueba-de-resultados)
- [Validación](#validación)
- [Por qué la elección de Poisson es frágil](#por-qué-la-elección-de-poisson-es-frágil)
- [Aporte de las variables](#aporte-de-las-variables)
- [Mercados de goles y hándicap](#mercados-de-goles-y-hándicap)
- [Todas las configuraciones](#todas-las-configuraciones)
- [Limitaciones](#limitaciones)
- [Cómo reproducir los resultados](#cómo-reproducir-los-resultados)

Las fórmulas, las variables y las reglas están en el [protocolo](protocolo.md), que se publicó antes de entrenar. En log
loss, RPS, Brier y ECE, **un valor menor es mejor**. En las diferencias, un valor negativo favorece al primer modelo.

## Conclusión

**El modelo elegido no demostró ser mejor que Elo en la prueba.** Por eso:

- **Ningún mercado puede llegar a "respaldado"** con esta versión. Víspera muestra **Sin apuesta**.
- Poisson y Elo superaron a la frecuencia histórica. Eso **no demuestra que superen al mercado**.
- **No se comparó con el mercado**, porque no hay cuotas históricas permitidas. Todavía no sabemos si podemos mejorarlo,
  y no se puede calcular el ROI ni el CLV de estos partidos.
- **No se ajustará nada con este resultado.** Una versión nueva necesitará otro protocolo y no podrá volver a usar esta
  prueba.

## Prueba de resultados

Se ejecutó **una sola vez**, con {matches['total']} partidos del {matches['first_day']} al {matches['last_day']}. La
configuración se publicó antes, en el commit [`{test['commit'][:7]}`](https://github.com/oswa900/premier-league-predictor/commit/{test['commit']}).
El [registro de uso](../reports/test_usage.json) se creó antes de abrir los datos reservados.

**Hipótesis:** Poisson tiene un log loss 1X2 menor que Elo. El límite superior unilateral del 95% debía ser menor que
cero. Fue de **{signed(h['upper_bound'])}**, así que la hipótesis **no se cumplió**.

{table(["Modelo", "Log loss", "Sin calibrar", "RPS", "Brier", "Acierto", "ECE"], test_rows(t))}

"Sin calibrar" es el log loss antes de ajustar la temperatura. Las demás métricas incluyen la calibración.

{table(["Comparación", "Diferencia", "Intervalo del 95%", "Intervalo por semanas"], comparison_rows(t))}

Poisson y Elo fueron mejores que la frecuencia histórica. Entre ellos, la diferencia **no es concluyente**: el intervalo
incluye el cero, así que tampoco se demostró que Elo sea mejor que Poisson.

Log loss por temporada. La cantidad de partidos está entre paréntesis:

{table(["Modelo", *test_labels], season_rows(t))}

2026-27 tiene pocos partidos, así que por sí sola no permite sacar conclusiones.

### Qué pasó con el rendimiento

El log loss empeoró entre la validación y la prueba:

- Poisson: {num(selected['log_loss'])} → {num(t['models']['selected']['metrics']['log_loss'])} ({signed(drop['selected'])}).
- Elo: {num(elo['log_loss'])} → {num(t['models']['elo']['metrics']['log_loss'])} ({signed(drop['elo'])}).
- Frecuencia: {num(v['families']['frequency']['metrics']['log_loss'])} → {num(t['models']['frequency']['metrics']['log_loss'])} ({signed(drop['frequency'])}).

La frecuencia también empeoró, así que estos partidos pudieron ser más difíciles de predecir. Poisson y Elo empeoraron
más, y **no se investigó la causa**. La validación usó cinco temporadas e incluyó la pandemia.

**Calibrar empeoró los tres modelos en la prueba.** La temperatura de 1X2 de Poisson, {num(final['temperatures']['outcome'], 3)},
hizo más extremas sus probabilidades. Este riesgo se publicó antes de la prueba. La regla no se cambiará después de ver
el resultado.

La siguiente tabla compara las probabilidades con lo que ocurrió. Una pendiente menor que 1 indica que fueron
demasiado extremas. Los valores ideales son 0 y 1:

{table(["Modelo y resultado", "Intercepto", "Pendiente"], line_rows(t))}

No se calcularon intervalos para esta tabla. La recta de la frecuencia no se muestra, porque sus probabilidades casi no
cambian entre partidos y el ajuste no es útil. Está en el [informe completo](../reports/test.json).

## Validación

Se evaluaron **36 configuraciones** con {v['matches']['outer']:,} partidos de 2019-20 a 2023-24. La configuración de cada
familia se eligió antes de cada temporada, con las tres anteriores. La tabla mide ese proceso completo:

{table(["Familia", "Log loss", "RPS", "Brier", "Acierto", "ECE", "Pandemia", "Sin pandemia"], family_rows(v))}

Las dos últimas columnas muestran el log loss.

**Modelo bayesiano:** pudo competir. En las simulaciones previas, la correlación promedio fue de
{num(b['mean_correlation'], 3)} (mínimo exigido: 0.8). Los intervalos del 90% incluyeron el {pct(b['coverage_90'])} de los
valores reales; el protocolo aceptaba entre el 80% y el 97%.

Así se compararon las familias, en el orden del protocolo:

{table(["Familia nueva y referencia", "Diferencia", "Temporadas mejores", "Límite superior", "Valor p", "Decisión"], step_rows(v))}

Para reemplazar a la referencia, una familia debía mejorar 0.002 o más, ganar en 4 de 5 temporadas, tener un límite
superior menor que cero y un valor p de 0.05 o menos. El límite tiene en cuenta los 36 intentos.

## Por qué la elección de Poisson es frágil

Poisson reemplazó a Elo por muy poco:

- **Con la semilla del protocolo**, el límite superior fue de
  {'−' if final['steps'][1]['upper_bound'] < 0 else '+'}{abs(final['steps'][1]['upper_bound']):.5f}.
- **Con otras 50 semillas**, el límite fue menor que cero solo en 18. Los valores fueron de −0.00055 a +0.00067.
- **Con 200,000 remuestreos**, fue de +0.00015 por fechas y de +0.00016 por semanas. En ambos casos, Poisson **no habría
  reemplazado a Elo**.

Los dos últimos análisis se hicieron después de ver la validación y antes de la prueba. **No cambiaron la elección**,
porque el protocolo fijaba la semilla y los 10,000 remuestreos. La prueba tampoco demostró que Poisson fuera mejor.

La pandemia también influyó. La ventaja de Poisson sobre Elo fue de
{num(elo['log_loss'] - selected['log_loss'])} en total, pero de
{num(elo['without_pandemic']['log_loss'] - selected['without_pandemic']['log_loss'])} sin esos partidos. Poisson estima
por separado la localía de ese periodo y Elo no.

## Aporte de las variables

Se compararon las regresiones con un grupo adicional y las que solo usan la base (Elo y goles esperados), con el mismo
valor de C:

{table(["Grupo agregado", "C", "Diferencia", "Intervalo del 95%", "Intervalo por semanas"], group_rows(v))}

**Ningún grupo demostró mejorar la base.** Todos los intervalos incluyen el cero. Eso no demuestra que los datos no
influyan en el fútbol; solo que no se demostró una mejora aquí. Este análisis no cambió la elección.

Las reglas quitaron los siguientes indicadores porque tenían menos de 200 casos, movían una probabilidad más de 5 puntos
o no variaban:

{table(["Configuración", "Indicadores quitados", "Temporadas con algún indicador quitado"], removed_rows(v))}

Cada fila reúne todas las temporadas. Un indicador puede haberse quitado solo en algunas. El informe no guarda cuál de
las reglas lo quitó.

## Mercados de goles y hándicap

La tabla muestra el log loss **en la prueba**. Todos los mercados de cada modelo salen de una misma matriz de marcadores.
La frecuencia histórica por mercado se calcula por separado, solo con los partidos permitidos:

{table(["Mercado", "Poisson (elegido)", "Elo", "Frecuencia por mercado"], goal_rows(t["goals"], ["selected", "elo", "historical_frequency"]))}

- Elo no predice goles. Su matriz usa un Dixon-Coles fijo, ajustado a las probabilidades 1X2 de Elo.
- **Más de 3.5:** la frecuencia por mercado fue mejor que Poisson y Elo.
- **No se calcularon intervalos para estas diferencias**, así que no demuestran que un modelo sea mejor en un mercado.
- Los informes también incluyen Brier, ECE y la frecuencia real de los mercados, salvo del marcador exacto.

Sin cuotas históricas, estos resultados **no demuestran que haya apuestas con valor**.

## Todas las configuraciones

Log loss de la validación, en las mismas cinco temporadas. Todas se publican, incluidas las que empeoran. Las columnas de
cada temporada usan las probabilidades calibradas:

{table(["Configuración", "Sin calibrar", "Calibrada", *labels], configuration_rows(v))}

Ninguna configuración falló, y todas las matrices se ajustaron correctamente. La configuración final no quedó en un
límite de la búsqueda. **Naive Bayes** se incluyó solo como referencia y no podía elegirse. Antes de calibrar, tuvo
el peor log loss. Supone que las variables son independientes entre sí, aunque muchas se calculan con los mismos
resultados. Esto puede hacer que se confíe demasiado, aunque **no se probó que sea la única causa**.

## Limitaciones

- **La prueba ya se usó.** No sirve para elegir o mejorar otra versión.
- **La elección de Poisson fue frágil**, y la prueba no confirmó su ventaja sobre Elo.
- **Son pocas temporadas.** Los equipos, los técnicos y la competencia pueden cambiar.
- **No hay datos históricos permitidos** de cuotas, tiros, xG, árbitro, lesiones ni alineaciones. Tampoco se evaluaron los
  viajes ni el descanso con otras competiciones.
- **Las fuentes muestran su versión actual.** D−2 reduce el riesgo de usar información futura, pero no demuestra qué se
  publicó antes de cada partido.
- **Durante la auditoría se vieron algunos marcadores del periodo de prueba.** No se usaron para elegir modelos ni
  umbrales.

## Cómo reproducir los resultados

Necesitas los mismos originales, código y dependencias. El repositorio no incluye los datos, y las fuentes pueden
cambiar. Si la versión de los datos no es `{validation['data_version']}`, el programa se detiene.

```powershell
.\\run.ps1 validate --workers 3   # Se puede repetir: solo usa datos de desarrollo
.\\.venv\\Scripts\\python scripts\\make_model_docs.py --check
```

`validate` reemplaza `reports/validation.json` y debe dar la huella de resultados
`{validation['results_sha256'][:16]}`. Antes de la prueba, se ejecutó con 10 y 3 procesos y dio resultados idénticos.
Después se agregó la referencia de frecuencia; todo lo demás no cambió.

**La prueba no se puede repetir.** Estos archivos permiten comprobar qué se ejecutó:
[configuración fijada](../config/frozen.json), [registro de uso](../reports/test_usage.json) y
[resultado](../reports/test.json). La huella del resultado es `{test['results_sha256'][:16]}`. Los informes solo contienen
totales, no los resultados de cada partido.
"""


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    text = build()
    if "--check" in sys.argv[1:]:
        same = TARGET.exists() and TARGET.read_text(encoding="utf-8") == text
        print("docs/modelos.md coincide con los informes" if same else "docs/modelos.md NO coincide con los informes")
        return 0 if same else 1
    TARGET.write_text(text, encoding="utf-8", newline="\n")
    print("docs/modelos.md: creado")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
