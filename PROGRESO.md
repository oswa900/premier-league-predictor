# Progreso

Este archivo permite continuar el proyecto en otra sesión. Se actualiza al terminar cada fase.

## Estado

| Fase | Estado |
|---|---|
| 0. Base | **Terminada** (30/11/2026) |
| 1. Datos | **Terminada** (30/11/2026) |
| 2. Flujo completo | **Terminada** (30/11/2026). Se aprobaron el nombre "Víspera" y el diseño |
| 3. Protocolo y modelos | **Terminada** (30/11/2026) |
| 4. Prueba de resultados (una sola vez) | **Terminada y usada** (30/11/2026). **La hipótesis no se cumplió.** No se puede repetir |
| 5. Mercado en vivo | **En pausa: falta decidir el alcance** |
| 6. Automatización | Pendiente: pedir permiso antes de crear la tarea de Windows |
| 7. Web completa | Pendiente |
| 8. Entrega | Pendiente |

## Decisiones aprobadas (30/11/2026)

1. **football-data.co.uk está descartada**, junto con las copias derivadas. Sus condiciones excluyen los productos de
   entrenamiento de datos con bots, scrapers o IA, y su `robots.txt` bloquea a los agentes de Anthropic. No se vuelve a
   consultar.
2. **Tampoco se usan** la API de FPL, vaastav, OddsPapi, odds-api.io, Footiqo, Betfair, StatsBomb, el clima de
   Open-Meteo ni las cuotas de football-charts.
3. **football-data.org** es otro sitio. Sirve para el calendario y los resultados recientes. Sus datos se guardan aparte
   en `data/operational/` para poder borrarlos. No se usan para entrenar ni en la prueba histórica. La web debe mostrar:
   "Football data provided by the Football-Data.org API".
4. **Hora de decisión:** 18:00 de Londres del día anterior al partido (D−1). Solo se usan resultados hasta D−2, tanto en
   las pruebas históricas como en vivo.
5. **No hay cuotas históricas.** La prueba de 2024-27 compara el modelo con Elo y la frecuencia histórica, no con el
   mercado. La comparación con el mercado se hace en vivo, con una mezcla fija de 90% mercado y 10% modelo, en dos
   bloques separados: A (380 partidos) y B (al menos 1,570), por mercado.
6. **Ningún mercado empieza como "respaldado".** Mientras no cumpla los criterios, la web muestra "Sin apuesta".
7. **Créditos de The Odds API:** máximo 200 al mes para este proyecto. Ninguna consulta puede llevar el total de la
   cuenta por encima de 440. Las consultas con costo no se reintentan.
8. **Separación de la prueba:** el código de desarrollo no puede leer partidos desde el 01/08/2024.
9. **Git:** commits de `oswa900`, sin coautores ni atribución. El 30/11/2026 se autorizó subir los cambios a
   <https://github.com/oswa900/premier-league-predictor>, que es **público**. El historial se revisa antes de cada
   subida, y no se reescribe el historial remoto sin permiso.

## Cambios durante el desarrollo

- **Sin pandas (30/11/2026):** Smart App Control, una protección de Windows, bloqueó un archivo de pandas 3.1.2. No se
  desactivó ni se evadió la protección. Se quitó pandas; NumPy, SQLite y `csv` cubren lo necesario. Las demás bibliotecas
  de Python cargaron bien. TypeScript 7.0.2, Vite 8.4.0 y Edge con Playwright también funcionaron con la protección
  activa.

- **Wikipedia sin API (30/11/2026):** `robots.txt` excluye `/w/`, donde está `api.php`. Solo se descargan artículos
  normales, de uno en uno y con 5 segundos entre solicitudes. Se autorizó incluir el enlace a este proyecto en la
  identificación (`User-Agent`), **solo para Wikipedia**.
- **Rutas cortas (30/11/2026):** una prueba superó el límite de 260 caracteres de Windows. Los originales se guardan en
  `objects/<huella>`, y sus nombres están en `manifest.jsonl`.
- **Registros de `httpx` desactivados:** pueden mostrar URLs completas, y la clave de The Odds API va en la URL.
- **Championship:** football-charts sirve como segunda fuente de 2023-24 a 2025-26.

- **Web (30/11/2026):** Preact 11.2.0, compilado con Vite y TypeScript. La tipografía Archivo y su licencia están en el
  proyecto. `npm` no ejecuta scripts de instalación. La API local solo permite leer datos.
- **Modelo piloto `pilot-elo-1`:** usa valores fijos que no se ajustaron: K = 20, localía = 65, empate = 0.68, e inicio de
  1500 en Premier y 1350 en Championship. Sus pronósticos se marcan como no evaluables y **nunca contarán como
  evidencia**. La Championship 2026-27 no se usa porque openfootball solo tiene 95 resultados.
- **Cierres:** los pronósticos se guardan durante la hora anterior, y la hora se vuelve a consultar antes de guardar. Si
  se pierde un cierre, no se calcula después. Si cambia la fecha de un partido, el pronóstico se retira. Las decisiones
  anteriores al 01/12/2026 no cuentan como perdidas, porque el historial todavía no existía.
- **`live/forecast.py` lee los datos reservados para la prueba**, solo para actualizar la fuerza de los equipos. No
  calcula métricas con ellos.

- **Protocolo 2 (30/11/2026):** [docs/protocolo.md](docs/protocolo.md) y `config/protocol.json`, con sus huellas en
  `config/protocol.lock.json`. Incluye 36 configuraciones. Si cambia, el programa no lo acepta. La versión 1 está en el
  commit `fcbca8b`. Se reemplazó **antes de entrenar, simular o evaluar cualquier modelo**, porque una de sus reglas podía
  usar información futura para decidir si se incluía un indicador. También se aclaró la simulación bayesiana.
- **Variables:** los cambios de técnico pueden competir, porque al menos el 95% tiene equipo y fecha en cada una de las 24
  temporadas de desarrollo (249 nombramientos). Los viajes no compiten: Wikidata respondió 403 y no se intentó con otra
  identificación. El descanso con Champions tampoco, porque faltan las demás copas europeas y las inglesas.

## Comprobaciones

- **football-data.org:** `GET /v4/competitions/PL` respondió 200 con la clave local y mostró la temporada 2026-27,
  jornada 13. El plan gratis permite 10 consultas por minuto, según sus políticas. Permite las temporadas 2023-24 a
  2025-26; 2022-23 respondió 403. Las consultas por club incluyen la Champions. **Falta medir el retraso.**
- **The Odds API:** solo se hicieron consultas sin costo (`/sports` y `/events`). La liga es `soccer_epl`. La cuenta tenía
  6 créditos usados y 494 disponibles. Después se hizo **una prueba de 3 créditos**: los tres mercados están disponibles
  en `eu`. La cuenta quedó con 9 usados y 491 disponibles. **Este proyecto ha gastado 3.** Solo **11** de los 20
  partidos servían para evaluar el hándicap. Antes se publicó 13 por error: se contó cualquier línea de media unidad,
  aunque el protocolo exige que sea la línea principal.
- **Liga MX, antes de empezar** (para comprobar al final que no cambió):
  - Commit: `9f512ba4016f66bab3b1c1a2de172e47cd203076`, sin cambios pendientes.
  - Huella SHA-256 del XML de la tarea `LigaMX-Predictor-Update`:
    `245c854f06db7e6c673f26d2fab089d04735c6ebd94a8c822ba50e292f643c83`.
- **Transparencia:** durante la auditoría se vieron algunos marcadores del periodo de prueba al revisar el formato de
  openfootball. No se calcularon métricas ni se usaron para elegir modelos o umbrales.

- **Fase 0:** pasan 27 pruebas sin internet. También pasaron en un clon nuevo, dentro de una carpeta con espacios y
  acentos, con dependencias instaladas desde los archivos bloqueados. El clon no incluía claves. Los controles de Git
  detuvieron tres commits de prueba: uno con un archivo no permitido, otro con una identidad distinta y otro con
  coautores. Al terminar, Liga MX tenía el mismo commit, no había cambios pendientes en Git y la huella de su tarea era
  la misma. También coincidían el tamaño y la fecha de los archivos de su carpeta `config`.

- **Fase 1:** pasan 152 pruebas sin internet. Se aceptaron 22,168 partidos, en la versión `adf2d3041010c810`. Todos los
  controles pasaron, y una segunda ejecución dio la misma versión. Los 40 partidos revisados coincidieron con los textos
  originales. Los 6 conflictos son registros repetidos de football-charts; en cada caso, uno solo coincide exactamente
  con openfootball. Para 2026-27 hay 120 resultados confirmados y ninguno sin confirmar. El detalle está en
  [docs/datos.md](docs/datos.md).

- **Fase 2:** pasan 210 pruebas sin internet y 19 en Edge. Se probó la fuga de datos en **todo el flujo**: cambiar
  resultados desde D−1 no modifica el pronóstico, pero cambiarlos hasta D−2 sí. Con datos reales, los 30 partidos
  próximos coincidían en la consola, la API y la web. El servidor solo escuchaba en `127.0.0.1`. Las pruebas de Edge usan
  datos inventados en una carpeta aparte e incluyen clics, errores, teclado, seguridad, cuatro tamaños y ambos temas.
  Encontraron un texto que sobresalía a 320 px solo en algunas fechas, y se corrigió.
- **Aviso pendiente:** la herramienta de pruebas de FastAPI recomienda cambiar `httpx` por `httpx2` en el futuro. No
  afecta a la aplicación.

- **Fase 3, validación (30/11/2026):** se ejecutó con el código de `5580e4a`, publicado antes de usar datos reales. Se
  evaluaron las 36 configuraciones con 1,900 partidos externos (2019-20 a 2023-24). Dos ejecuciones, con 10 y 3
  procesos, dieron las mismas huellas: `260c6d61eef6b2d1` (resultados) y `8fdc4795f6f6d475` (pronósticos).
  - **Modelo bayesiano:** pasó la simulación previa, con una correlación promedio de 0.950 y una cobertura del 93.5% en
    los intervalos del 90%.
  - **Elegido:** `poisson-h365`. Su familia tuvo un log loss externo de 0.9736; Elo, 0.9833; y la frecuencia, 1.0701.
    Dixon-Coles, el modelo bayesiano, la regresión, boosting y el ensamble no superaron a Poisson.
  - **La elección es muy frágil.** El límite superior frente a Elo fue de −0.00005 con la semilla del protocolo. Con
    otras 50 semillas, solo quedó por debajo de cero en 18; con 200,000 remuestreos, fue de +0.00015 y Poisson no habría
    reemplazado a Elo. Este análisis se hizo después de ver el resultado y **no cambió la elección**, porque el protocolo
    fija la semilla y la cantidad de remuestreos.
  - **La pandemia influye mucho.** La ventaja sobre Elo fue de 0.0096 en total, pero de 0.0034 sin esos partidos. Poisson
    separa esa localía y Elo no. En 2022-23, Elo fue mejor.
  - **Ningún grupo de variables demostró mejorar la base:** todos los intervalos del 95% incluyen cero.
  - **Calibrar no ayudó al elegido:** el log loss de `poisson-h365` pasó de 0.9718 a 0.9722. Su temperatura final (0.864)
    hace más extremas las probabilidades. En Liga MX también fue menor que 1 y el rendimiento empeoró en la prueba, así
    que es un riesgo. La regla no se cambió.

- **Fase 4, antes de la prueba:** se agregó el código de la prueba y se repitió la validación. Los resultados fueron
  idénticos; solo se agregó la referencia de frecuencia, por lo que su huella ahora es `914b5f7d4df50362`. El ensayo
  funcionó con 760 partidos de desarrollo y no abrió los datos reservados. `config/frozen.json` guarda los modelos
  `poisson-h365`, `elo-k20` y `frequency`, sus temperaturas y todas las huellas.

- **Fase 4, prueba única (30/11/2026, hora de México):** se ejecutó con el commit `d177c1a`, que ya estaba en GitHub, y
  terminó sin errores. Incluyó 810 partidos. Huella del resultado: `70da8cdbed5b9399`.
  - **La hipótesis no se cumplió:** el límite superior unilateral entre Poisson y Elo fue de +0.0128 y debía ser menor
    que cero. **Ningún mercado puede llegar a "respaldado" con esta versión.**
  - Log loss: Elo, 1.0209; Poisson, 1.0250; frecuencia, 1.0867. La diferencia entre Poisson y Elo fue de +0.0041
    (intervalo del 95%: −0.0060 a +0.0144), así que no es concluyente. Ambos superaron a la frecuencia.
  - La calibración empeoró los tres modelos. Poisson obtuvo 1.0199 sin calibrar y 1.0250 calibrado. **No se cambió nada
    después de ver el resultado.**
  - `docs/modelos.md` se crea con `scripts/make_model_docs.py`. Usa `--check` para comprobar sus cifras.

## Comandos

La [instalación y los comandos](README.md#instalación) están en el README. Para revisar el próximo commit y todo el
historial:

```powershell
.\.venv\Scripts\python scripts\check_repo.py --history
```

## Siguiente paso

**Falta decidir el alcance de la fase 5.** La prueba de resultados impide que cualquier mercado llegue a "respaldado" con
esta versión. Esta versión puede compararse con el mercado para responder la pregunta principal, pero **no podrá
recomendar apuestas**. Reunir A y B tomaría más de 5 temporadas, y unas 9 para el hándicap.

Hasta ahora, la fase 5 tiene estas partes, incluidas en las 414 pruebas sin internet:

- `markets/margin.py`: métodos de potencia, proporcional y de Shin.
- `markets/settlement.py`: liquidación, devoluciones, líneas de cuartos, cuota justa y cuota mínima.
- `markets/odds.py`: lectura y control de cuotas, y probabilidades del mercado según el protocolo.

**Ambigüedad del protocolo en vivo:** pide ajustar a la vez 1X2 y hándicap, pero entre −0.5 y +0.5 el hándicap depende
por completo del 1X2. En la captura guardada, las dos probabilidades difieren entre 0.0002 y 0.0120, así que ninguno de
esos 13 partidos coincide exactamente. Antes del primer partido evaluable, hay que publicar un **complemento del
protocolo en vivo**, con sus huellas, la tolerancia, la casa, N y la fecha de inicio. La tolerancia no se puede elegir
con resultados. El complemento **no permite repetir la prueba ni cambia su resultado negativo**.

Después de decidir el alcance:

1. Preparar la matriz de mercado, la mezcla 90/10, la incertidumbre y el modelo fijado para el flujo en vivo.
2. Publicar el complemento y terminar la fase 5.
3. Continuar con la automatización (pedir permiso antes de crear la tarea), la web completa y la entrega.

El código de `models`, `evaluation` y `data` forma parte de las huellas de la prueba. Si cambia, se debe repetir la
validación y comprobar que los resultados sean iguales. **No se deben cambiar `reports/test.json`,
`reports/test_usage.json` ni `config/frozen.json`.**
