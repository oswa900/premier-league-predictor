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
| 5. Mercado en vivo | **Terminada con alcance reducido** (30/11/2026): capturas piloto y Víspera informativa. Los bloques A y B no se iniciaron |
| 6. Automatización | **Terminada** (30/11/2026). Se autorizó y se creó la tarea de Windows |
| 7. Web completa | **Terminada** (30/11/2026) |
| 8. Entrega | **Terminada** (30/11/2026). El proyecto se cerró el 01/12/2026, sin iniciar el piloto en vivo |

## Decisiones aprobadas (30/11/2026)

1. **football-data.co.uk está descartada**, junto con las copias derivadas. Sus condiciones excluyen los productos de
   entrenamiento de datos con bots, scrapers o IA, y su `robots.txt` bloquea a los agentes de Anthropic. No se vuelve a
   consultar.
2. **Tampoco se usan** la API de FPL, vaastav, OddsPapi, odds-api.io, Footiqo, Betfair, StatsBomb, el clima de
   Open-Meteo ni las cuotas de football-charts.
3. **football-data.org** es otro sitio. Sirve para el calendario y los resultados recientes. Sus datos se guardan aparte
   en `data/operational/` para poder borrarlos. El historial también contiene algunos. No se usan en el entrenamiento
   histórico, la validación ni la prueba. Sus resultados confirmados sí actualizan el modelo en vivo. La web debe
   mostrar: "Football data provided by the Football-Data.org API".
4. **Hora de decisión:** 18:00 de Londres del día anterior al partido (D−1). Solo se usan resultados hasta D−2, tanto en
   las pruebas históricas como en vivo.
5. **No hay cuotas históricas.** La prueba de 2024-27 compara el modelo con Elo y la frecuencia histórica, no con el
   mercado. El plan era hacer la comparación en vivo con una mezcla de 90% mercado y 10% modelo, en los bloques A (380
   partidos) y B (al menos 1,570), por mercado. **No se inició**, según la decisión 10.
6. **Ningún mercado empieza como "respaldado".** Mientras no cumpla los criterios, la web muestra "Sin apuesta".
7. **Créditos de The Odds API:** máximo 200 al mes para este proyecto. Ninguna consulta puede llevar el total de la
   cuenta por encima de 440. Las consultas con costo no se reintentan.
8. **Separación de la prueba:** el código de desarrollo no puede leer partidos desde el 01/08/2024.
9. **Git:** commits de `oswa900`, sin coautores ni atribución. El 30/11/2026 se autorizó subir los cambios a
   <https://github.com/oswa900/premier-league-predictor>, que es **público**. El historial se revisa antes de cada
   subida, y no se reescribe el historial remoto sin permiso.
10. **Alcance después de la prueba, opción A:** las cuotas se capturan solo como **piloto** y Víspera es informativa. Los
    partidos del piloto **nunca** cuentan como evidencia. La mezcla 90/10 y los bloques A y B quedan para una versión
    futura, con un protocolo nuevo y partidos nuevos. La prueba única no se repite y su resultado negativo no se oculta.
11. **Tarea de Windows:** se autorizó `Vispera-PremierLeague-Update`. No cambia la de Liga MX.
12. **Cierre (01/12/2026):** el proyecto queda como portafolio y se eliminó la tarea de Windows **antes de la primera
    captura real**. El historial está vacío: no hay capturas ni pronósticos guardados. Solo se gastaron 3 créditos, en la
    prueba de cobertura. El código de la automatización se conserva, y la tarea se puede volver a crear con
    `install-task`.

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
- **Modelo piloto `pilot-elo-1` (reemplazado en la fase 6 por `poisson-h365`):** usaba valores fijos que no se ajustaron: K = 20, localía = 65, empate = 0.68, e inicio de
  1500 en Premier y 1350 en Championship. Sus pronósticos se marcan como no evaluables y **nunca contarán como
  evidencia**. La Championship 2026-27 no se usa porque openfootball solo tiene 95 resultados.
- **Modelo en vivo:** usa la configuración de `config/frozen.json`. Una prueba automática comprueba que sus pronósticos
  coincidan con los del programa de la prueba. Entrenarlo con 200 remuestreos tarda unos 8.5 segundos. Antes, toda la
  actualización tardaba 88, porque usar varios hilos hacía más lentos estos cálculos tan pequeños.
- **`update` reemplaza al comando `forecast`**, que se eliminó.
- **Redondeo en la web:** una misma probabilidad siempre muestra el mismo porcentaje. Antes, la gráfica de 1X2 lo ajustaba
  para sumar 100, y una opción podía mostrar 23% en la gráfica y 24% en la tabla. Ahora, las tres pueden sumar 99 o 101.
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

- **Fases 5 a 7 (30/11/2026, hora de México):** se agregaron las pruebas de estas partes.
  - **Capturas:** el inicio se guarda antes de gastar, y solo se hace un intento. Las pruebas incluyen fallos, cortes, PC
    apagada, cambios de horario y límites de créditos. Un corte en plena captura se registra y **no se repite el gasto**.
  - **Modelo:** las pruebas incluyen archivos dañados, cambios de más de 10 puntos, vuelta a la versión anterior y fallos
    al guardar. Un modelo dañado no se reemplaza automáticamente.
  - **Actualización real y gratuita:** todos los pasos terminaron bien y no gastaron créditos. La tarea terminó con el
    código 0, y la huella de la tarea de Liga MX no cambió.
  - **Web con datos reales:** los 30 partidos coincidieron en la consola, la API y la web. Los partidos jugados de la
    tabla suman 240, lo que corresponde a 120 resultados. Todas las páginas se abrieron sin errores y el servidor solo
    escuchaba en `127.0.0.1`.
  - **Día simulado en Edge:** incluye partidos, cuotas, valor simulado, cierre, capturas perdidas, resultados e
    historial. Usa datos inventados en una carpeta temporal.
  - **Errores encontrados y corregidos:** el filtro del calendario omitía los equipos que solo jugaban como visitantes;
    dos textos sobresalían a 320 px; la siguiente captura podía mostrar una ya hecha; un modelo dañado impedía abrir la
    página Datos; y había porcentajes distintos por el redondeo.

- **Fase 8 (30/11/2026, hora de México):** pasan **485 pruebas sin internet y 31 en Edge**. La última comprueba que el
  entrenamiento use un solo hilo, y falla si se quita ese límite.
  - **Instalación limpia:** se probó con un clon de GitHub (`5ef4609`), sin claves, en una carpeta con espacio y acento.
    Se instalaron las dependencias bloqueadas, se compiló la web y pasaron las 484 pruebas sin internet que había en ese
    commit y las 31 de Edge. `npm` no encontró vulnerabilidades conocidas.
  - **Límite de Windows:** en una carpeta con una ruta muy larga, la instalación falló por el límite de 260 caracteres. La
    guía pide una ruta de 120 caracteres o menos.
  - **Datos:** desde los mismos originales, el clon creó la misma versión: `adf2d3041010c810`.
  - **Validación:** el clon la repitió con 6 procesos. El informe completo fue idéntico, salvo la fecha de creación. Las huellas
    fueron las mismas: `914b5f7d4df50362` (resultados) y `8fdc4795f6f6d475` (pronósticos). **La prueba única no se
    repitió.**
  - **Modelo en vivo:** el primer modelo se creó cuando el entrenamiento todavía usaba varios hilos, y el código actual
    no podía reproducir su versión. Los coeficientes diferían hasta 3 × 10⁻¹⁶. Antes de guardar cualquier pronóstico, se
    creó otro con los controles normales (`0e2cfee2be820c3a`). Las probabilidades 1X2 cambiaron como máximo 2 × 10⁻¹⁶.
    Otros dos entrenamientos dieron la misma versión, con sus 201 ajustes idénticos. **En otro procesador podrían cambiar
    los últimos decimales y la versión.**
  - **Datos reales, después de corregir el redondeo:** la consola y la API coincidieron. La web coincidió con la API en
    los 30 partidos, y la gráfica de 1X2 con la tabla en los 29 que tenían pronóstico. El otro ya había pasado su cierre.
  - **Suspensión real:** la PC se suspendió unos 11 minutos, sin capturas previstas en ese tiempo. La tarea volvió a ejecutarse 3
    segundos después de reactivarse y terminó bien. No se cambió la configuración de energía.
  - **Huellas:** el código, el protocolo, la configuración, la validación y la prueba no cambiaron. El historial era
    válido y todavía estaba vacío.
  - **Créditos:** en la última consulta, la cuenta tenía 9 usados. Este proyecto gastó 3 en noviembre y 0 en diciembre.
  - **Liga MX:** no cambiaron su commit, su estado en Git, la huella de su tarea ni el tamaño y la fecha de los archivos
    de `config`.
  - **Documentos:** se comprobaron los enlaces internos, anclas, comandos y archivos mencionados. Las cifras de
    `docs/modelos.md` coinciden con los informes. Los enlaces externos no se volvieron a visitar.

- **Mejoras finales (01/12/2026):** no cambian el modelo, el protocolo ni la prueba. Pasan **507 pruebas sin internet y
  31 en Edge**.
  - **`Vispera.cmd`:** abre la web con doble clic. `serve` reconoce si Víspera ya está abierta o si otro programa usa el
    puerto. Al probarlo como con un doble clic, se encontró un error: el servidor no respondía hasta que terminaba la
    acción de abrir el navegador. Se corrigió, y una prueba falla si se quita la corrección.
  - **`backup`:** copia `data/live` y comprueba la copia. Las pruebas incluyen datos dañados, copias incorrectas, un disco
    lleno, otra actualización en curso y la restauración de una copia.
  - **Textos:** la web aclara que los pronósticos usan resultados reales y explica "Piloto", "Sin evidencia" y los
    estados.
  - **Licencia MIT:** solo cubre el código. Los datos de las fuentes y la tipografía tienen sus propias condiciones.

## Comandos

La [instalación](README.md#inicio-rápido) está en el README, y todos los comandos, en la [guía de
uso](docs/uso.md#comandos). Para revisar el próximo commit y todo el historial:

```powershell
.\.venv\Scripts\python scripts\check_repo.py --history
```

## Sin probar

- **Las capturas programadas y el guardado de pronósticos reales.** Solo se probaron con datos inventados, porque la tarea
  se eliminó antes de la primera captura. La única consulta real de cuotas fue la prueba de cobertura.
- El cierre de un pronóstico con un resultado real y el retraso de los resultados de football-data.org.
- Un cambio de horario real y el funcionamiento durante semanas. Los cambios de horario se probaron con fechas
  simuladas.
- La fecha de reinicio de los créditos de The Odds API.
- **Si el modelo puede mejorar al mercado.** Con esta versión no se puede saber.

## Si se retoma el proyecto

1. Actualizar los datos con `update` y revisar la página **Datos**. Si hay una captura pendiente en ese horario, `update`
   también la intentará y puede gastar créditos. Las capturas y los pronósticos que no se hicieron desde el 01/12/2026 se
   registrarán como **perdidos**, sin completarse después. Es lo esperado.
2. Crear la tarea con `install-task` solo si se quiere iniciar el piloto. **No usar sus resultados para elegir modelos,
   pesos o umbrales.**
3. Si se retoma la comparación con el mercado, primero hay que publicar un **protocolo nuevo**, con la mezcla, la casa,
   el tamaño de la muestra, la fecha de inicio y la tolerancia entre 1X2 y hándicap. Solo contarán los partidos
   posteriores. Con los tamaños actuales, los bloques A y B tomarían más de 5 temporadas, y unas 9 para el hándicap.

**Tolerancia entre 1X2 y hándicap:** entre −0.5 y +0.5, el hándicap depende por completo del 1X2. En la captura de prueba,
las dos probabilidades difieren entre 0.0002 y 0.0120 en 13 partidos, así que no se puede exigir que sean iguales. La
tolerancia no se puede elegir con resultados.

El código de `models`, `evaluation` y `data`, entre otros archivos, forma parte de las huellas de la prueba. La
[arquitectura](docs/arquitectura.md#cómo-hacer-cambios) tiene la lista y explica qué hacer si cambia. **No se deben
cambiar `reports/test.json`, `reports/test_usage.json` ni `config/frozen.json`.**

Si vuelves a crear la tarea de Windows, usará los archivos de esta carpeta: elimínala antes de hacer cambios grandes.
