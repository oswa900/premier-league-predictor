# Datos

- [Fuentes que se usan](#fuentes-que-se-usan)
- [Fuentes descartadas](#fuentes-descartadas)
- [Datos que faltan](#datos-que-faltan)
- [Hora de decisión](#hora-de-decisión)
- [Cómo se acepta un partido](#cómo-se-acepta-un-partido)
- [Controles y resultados](#controles-y-resultados)
- [Temporada actual](#temporada-actual)
- [Cuotas y créditos](#cuotas-y-créditos)
- [Archivos](#archivos)
- [Licencias](#licencias)
- [Limitaciones](#limitaciones)

Las fuentes y sus condiciones se revisaron el 30/11/2026. Las condiciones pueden cambiar.

## Fuentes que se usan

| Fuente | Uso | Cobertura comprobada |
|---|---|---|
| [openfootball/england](https://github.com/openfootball/england) | Base de resultados y fechas | Premier desde 2000-01 y Championship desde 2004-05. En 2026-27 solo tiene 50 y 95 resultados |
| [Wikipedia en inglés](https://en.wikipedia.org/) | Segunda fuente de marcadores de Premier. No incluye fechas | 380 de 380 marcadores en cada temporada completa y 120 en 2026-27 |
| [football-charts](https://zenodo.org/records/23348754), archivo de Zenodo | Comprueba marcadores y fechas | Premier y Championship de 2023-24 a 2025-26. No incluye cuotas |
| [football-data.org](https://www.football-data.org/) | Calendario y resultados recientes | Premier 2026-27: 380 partidos, 120 terminados |
| [The Odds API](https://the-odds-api.com/) | Cuotas actuales | 1X2, total de goles y hándicap asiático en la región `eu` |

**football-data.org no es football-data.co.uk.** Son sitios distintos, y el segundo no se usa.

Resultados de las pruebas de football-data.org:

- El plan gratis permitió consultar la Premier de 2023-24 a 2025-26. La temporada 2022-23 respondió 403, y no se insistió.
- Las consultas por club también incluyen la Champions. En la prueba, Arsenal y Manchester United tenían 6 partidos
  cada uno. No aparecieron otras competiciones.
- El retraso real de los marcadores todavía no se ha medido.

## Fuentes descartadas

| Fuente | Motivo |
|---|---|
| football-data.co.uk y sus copias | Sus condiciones excluyen "data training products using automated bots/scrapers/AI", y su `robots.txt` bloquea a los agentes de Anthropic |
| API de Fantasy Premier League | No se pudo confirmar el permiso. Las condiciones generales de premierleague.com prohíben crear bases de datos con su contenido sin permiso escrito |
| vaastav/Fantasy-Premier-League | La licencia MIT cubre el código, pero los datos pertenecen a terceros |
| API de Wikipedia (`api.php`) | `robots.txt` excluye `/w/`. Solo se descargan artículos normales |
| Open-Meteo | No cubre toda la validación con ejecuciones identificadas, así que no se puede demostrar qué pronóstico existía antes de cada decisión |
| football-charts, cuotas | Son de pago |
| OddsPapi | Se decidió no usarla. Sus condiciones no mencionan el almacenamiento ni el entrenamiento de modelos |
| odds-api.io | No ofrece claves gratis nuevas, y no se pudieron leer sus condiciones |
| Footiqo | Prohíbe las descargas automáticas |
| Betfair | Respondió "Restricted" desde la conexión usada. No se evade el bloqueo |
| StatsBomb Open Data | No se pudo leer su acuerdo, y las temporadas previstas no cubren la validación |
| Beat the Bookie | No se encontró la licencia ni el origen de los datos |
| Understat, FBref y ClubElo | El proyecto no depende de ellas y no se volvieron a consultar |

Tampoco se usan openfootball/champions-league ni Wikidata. El primero no incluye las demás copas europeas ni las
inglesas, así que no permite calcular bien el descanso. Wikidata respondió 403 y no se intentó con otra identificación,
por lo que no hay datos de viajes.

## Datos que faltan

**No hay cuotas históricas permitidas y gratuitas para 2019-2024.** Por eso no se puede calcular el ROI ni el CLV de
esos años, ni comparar el modelo con el mercado en la prueba de resultados. Tampoco hay tiros, xG, árbitro, lesiones ni
alineaciones.

## Hora de decisión

La decisión se toma a las **18:00 de Londres del día anterior al partido (D−1)**. D es la fecha del partido en Londres.

Solo se pueden usar resultados **hasta D−2**, tanto en las pruebas históricas como en vivo. Así no hay que suponer a qué
hora terminó o se publicó un partido de D−1.

Las fuentes históricas muestran su versión **actual**. No demuestran qué mostraban en la fecha de cada partido. D−2
reduce este problema, pero no lo elimina.

Las horas de openfootball no se usan. Por ejemplo, el 16/08/2025 Sunderland aparece a las 14:00, y otros partidos que
parecen del mismo horario aparecen a las 15:00. El archivo podría mezclar zonas horarias.

## Cómo se acepta un partido

1. **Equipos:** el nombre o el identificador debe coincidir exactamente con `config/team_aliases.csv`. Nunca se
   relacionan por parecido.
2. **Marcador de Premier:** deben coincidir al menos dos fuentes. Si otra las contradice, el conflicto se registra. Si
   no hay mayoría, el partido queda fuera.
3. **Fecha:** si dos fuentes no coinciden y no hay una tercera con fecha, el partido queda fuera. Antes de 2023-24, la
   fecha viene **solo de openfootball**.
4. **Registro repetido:** deben coincidir exactamente la fecha y el marcador. Si no hay una única coincidencia exacta,
   el partido queda fuera.
5. **Championship:** de 2023-24 a 2025-26 se compara con football-charts. En las demás temporadas solo hay una fuente, y
   queda indicado en cada partido.
6. **Resultados administrativos, prórrogas y playoffs:** no se usan en los modelos.

Los lectores no ignoran líneas ni celdas desconocidas: se detienen con un error. Los marcadores son a 90 minutos más
compensación.

## Controles y resultados

| Control | Umbral | Resultado |
|---|---|---|
| Premier: calendario de cada temporada completa | 380 partidos, 20 equipos y cada pareja una vez en cada cancha | Aprobado en 26 temporadas |
| Championship: calendario de la fase regular | 552 partidos, 24 equipos y cada pareja una vez en cada cancha | Aprobado en 22 temporadas |
| Equipos sin relacionar y marcadores imposibles | 0 | 0 |
| Premier: marcadores en Wikipedia | 380 de 380 por temporada completa | Aprobado |
| Coincidencia de marcadores con cada segunda fuente | Al menos 99.5% por temporada completa | 100% |
| Premier: partidos aceptados por temporada completa | Al menos 99% | 100% |
| Coincidencia de fechas en 2023-26 | Al menos 99% por temporada | 100% |
| Dos partidos de un equipo el mismo día | 0 | 0 |
| Partidos de un equipo en días seguidos | Revisar todos | 0 casos |

Se aceptaron **22,168 partidos**: 9,930 de Premier y 12,238 de Championship.

- **Desarrollo:** 20,159 partidos anteriores al 01/08/2024.
- **Prueba y temporada actual:** 2,009 partidos desde esa fecha, en un archivo aparte que el código de desarrollo no
  abre.
- **Rechazado:** Bolton-Brentford de Championship 2018-19, por resultado administrativo.
- **Conflictos:** 6 registros repetidos en football-charts, en Championship 2025-26. En todos, un solo registro
  coincidía exactamente en fecha y marcador con openfootball. Corresponden a cuatro playoffs y a dos partidos que
  football-charts incluye dos veces, Blackburn-Sheffield Wednesday y Charlton-Portsmouth. **No se investigó por qué
  están repetidos esos dos partidos.**

Dos ejecuciones con los mismos originales crearon la misma versión de los datos:
`adf2d3041010c810`. El [informe de calidad](../reports/data_quality.json) tiene el detalle por temporada, sin marcadores.

**Revisión de una muestra:** se compararon 40 partidos de desarrollo con los textos originales, sin usar los lectores
del proyecto. Coincidieron los 40: 28 de Premier con openfootball y Wikipedia, y 12 de Championship con openfootball.
La comparación demuestra que los datos se copiaron bien, **no que las fuentes sean correctas**.

Las pruebas también agregan errores a propósito, como marcadores y fechas incorrectos o partidos faltantes o repetidos,
para comprobar que los controles los detectan.

## Temporada actual

`update`, `season` y la tarea automática usan el calendario y los resultados de football-data.org. Un resultado se confirma si Wikipedia u openfootball
tiene el mismo marcador y **ninguna** de las dos lo contradice. Si openfootball ya tiene el resultado, la fecha también
debe coincidir. Si algo no coincide, el resultado queda sin confirmar.

El 30/11/2026 había **120 resultados confirmados**, ninguno sin confirmar y 260 partidos sin terminar. Los horarios de
los 20 próximos partidos de The Odds API coincidían con football-data.org.

Los resultados confirmados **sí actualizan el modelo en vivo**, siempre con la regla D−2. Los de football-data.org no se
usaron en el entrenamiento histórico, la validación ni la prueba única.

## Cuotas y créditos

**Las capturas son un piloto.** Permiten mostrar las cuotas en la web y comprobar la cobertura. Ningún partido del piloto
cuenta como evidencia, y sus resultados no se usan para elegir pesos ni umbrales.

| Captura | Cuándo se hace | Uso |
|---|---|---|
| Decisión | De 17:00 a 17:55 de Londres, el día anterior al partido | Es la única que se guarda con el pronóstico |
| Referencia | Entre 15 y 5 minutos antes de cada horario de inicio | Muestra cómo cambiaron las cuotas. **No es el cierre oficial** |

Las dos necesitan un horario confirmado y se intentan una sola vez. Antes de gastar, una consulta gratuita comprueba que
The Odds API tenga un partido con esa fecha u hora. Las vistas previas pueden mostrar la última captura de cualquiera de
los dos tipos.

Cada cuota debe ser mayor que 1, estar completa y haberse actualizado como máximo 30 minutos antes. El margen implícito
debe estar entre 0.97 y 1.20. Las cuotas en contra (`h2h_lay`) **se excluyen**, y los demás motivos de rechazo se guardan
con la captura.

### Cobertura comprobada

La prueba del 30/11/2026 a las 23:33 UTC costó **3 créditos**. Después, la cuenta tenía 9 usados y 491 disponibles. Cada
consulta cuesta 3 porque pide tres mercados en una región.

Los 20 próximos partidos tuvieron esta cobertura:

| Mercado | Mínimo | Partidos que lo cumplen |
|---|---|---:|
| 1X2 | 5 casas | 20 |
| Más/menos de 2.5 goles | 3 casas con esa línea | 19 |
| Hándicap asiático, línea más común | 3 casas con la misma línea | 20 |
| Hándicap asiático, si la línea más común es de media unidad | 3 casas con esa línea | **11** |

La cuota más antigua se había actualizado 1.9 minutos antes. No hubo precios incompletos ni márgenes imposibles. Se
encontraron cuotas en contra (`h2h_lay`) de dos casas por partido, y el programa las excluye.

**Es una sola captura, fuera de la hora de decisión**, y no demuestra la cobertura futura. Solo las líneas de hándicap
de media unidad cuentan para evaluar ese mercado. Si se mantiene la proporción de 11 de 20, reunir sus 1,950 casos
tomaría unas 9 temporadas. Además, la línea de 2.5 podría faltar con más frecuencia en algunos tipos de partidos, así
que los resultados solo corresponderán a los partidos que la tengan.

**Corrección:** antes se publicaron 13 partidos y unas 8 temporadas. Ese conteo incluía cualquier línea de media
unidad con 3 casas, pero el protocolo solo permite usar la **línea principal**. El [protocolo](protocolo.md) aún
menciona 13 de 20 como ejemplo. Su texto está bloqueado y no se cambió, porque ese dato no modifica ninguna regla.

En 13 de los 20 partidos, la línea principal estaba entre −0.5 y +0.5. En esas líneas, el hándicap depende por
completo del 1X2. La diferencia entre ambos mercados fue de 0.0002 a 0.0120 (0.0071 en promedio). Por eso, **no se
puede exigir que coincidan exactamente**. Un protocolo futuro tendría que fijar una tolerancia antes de su primer partido
evaluable, sin usar resultados para elegirla.

### Control de créditos

- Máximo **200 créditos por mes UTC** para este proyecto, incluidos 10 para pruebas. El total de la cuenta no puede pasar
  de **440**, porque se comparte con Liga MX.
- Antes de cada gasto, consulta sin costo el consumo oficial. Si falta un dato o hay dudas, no gasta.
- Guarda la reserva **antes** de enviar la consulta, que se hace **una sola vez**. Si no se conoce el costo, cuenta la
  reserva completa.
- Se bloquea si el consumo oficial baja durante el mes, si el total de créditos de la cuenta no es 500 o si una consulta
  costó más de lo previsto.
- El cliente solo permite `/events` y `/odds`.

El límite de 440 reduce el riesgo de que ambos proyectos gasten a la vez, pero **no puede controlar a Liga MX**. Tampoco
se conoce la fecha oficial de reinicio de los créditos.

## Archivos

| Ruta | Contenido | En Git |
|---|---|:---:|
| `config/teams.csv`, `config/team_aliases.csv` | Equipos y nombres exactos | Sí |
| `config/deductions.csv` | Deducciones de puntos, con fecha y fuente. Solo cambian la tabla | Sí |
| `config/pilot.json` | Reglas de las capturas piloto, la incertidumbre y el cambio máximo del modelo | Sí |
| `config/protocol.json`, `config/protocol.lock.json` | Reglas de evaluación y huellas que detectan cambios | Sí |
| `config/frozen.json` | Configuración fijada antes de la prueba. **No se debe cambiar** | Sí |
| `config/local.properties` | Clave de football-data.org | **No** |
| `data/raw/` | Originales históricos. `manifest.jsonl` guarda su URL, fecha, SHA-256 y versión | No |
| `data/processed/` | Versiones de los datos y versión activa. Si falla un control, sigue activa la anterior | No |
| `data/operational/` | Datos de football-data.org y datos que dependen de ellos. Se puede borrar toda la carpeta | No |
| `data/live/` | Cuotas, artículos de la temporada actual, créditos, estado de la actualización e historial. **El historial también contiene datos de football-data.org**, y esta carpeta no se puede descargar otra vez: haz [copias de seguridad](uso.md#copias-de-seguridad) | No |
| `models/` | Versiones del modelo en vivo y versión activa, con sus huellas | No |
| `logs/` | Registro de errores, sin claves | No |
| `reports/data_quality.json` | Informe de calidad sin marcadores | Sí |
| `reports/validation.json` | Validación de las 36 configuraciones | Sí |
| `reports/test.json`, `reports/test_usage.json` | Resultado y registro de uso de la prueba única. **No se deben cambiar** | Sí |

Los originales nunca se sobrescriben. Si su huella SHA-256 no coincide, el programa se detiene. La clave de The Odds API
se lee de Liga MX y no se copia.

## Licencias

La [licencia MIT](../LICENSE) cubre el código del proyecto. **Los datos de las fuentes y la tipografía tienen sus propias
condiciones:**

- **openfootball:** CC0.
- **Wikipedia:** el texto usa CC BY-SA 4.0. El manifiesto guarda el artículo y la revisión usados. Cada solicitud incluye
  un enlace a este proyecto, como pide su política; no incluye nombres ni correos.
- **football-charts:** CC BY 4.0. Devetak, D. (2026). *Football Match Results and Goal Timing, 92 Leagues*. Zenodo. Data
  by football-charts.com. [DOI 10.5281/zenodo.23348754](https://doi.org/10.5281/zenodo.23348754). Los nombres se
  relacionan con los equipos del proyecto, y las horas UTC se convierten a Londres.
- **football-data.org:** *Football data provided by the Football-Data.org API*. Sus condiciones no mencionan el
  almacenamiento, los modelos ni las apuestas. Tras cancelar la cuenta, no se pueden mostrar sus datos. Para retirarlos,
  sigue la [guía de uso](uso.md#solución-de-problemas). Sus datos no se redistribuyen ni se usan en la validación o la
  prueba. Sus resultados confirmados sí actualizan el modelo en vivo.
- **The Odds API:** permite guardar y mostrar los datos, y entrenar modelos. No permite redistribuirlos como producto.

Esto es un resumen, no asesoría legal. Consulta las condiciones vigentes de cada fuente.

## Limitaciones

- Dos fuentes pueden tener el mismo origen. Que coincidan **no garantiza** que el dato sea correcto.
- Las fechas anteriores a 2023-24 tienen una sola fuente, igual que los resultados de Championship de esos años y los
  de 2026-27 en los datos históricos.
- No se puede reconstruir la información publicada antes de cada partido histórico.
- Wikipedia y football-data.org se podrían actualizar con retraso. Si faltan resultados, el pronóstico lo indica.
- La cobertura de cuotas se comprobó con una sola captura. Las de Pinnacle podrían llegar con retraso.
- **Durante la auditoría se vieron algunos marcadores del periodo de prueba** al revisar los formatos de las fuentes. No
  se usaron para calcular métricas ni para elegir modelos o umbrales.
- Durante la auditoría también se hicieron consultas que ya no se permiten:
  - Se usó la API de Wikipedia sin un medio de contacto, antes de leer sus reglas.
  - Se consultó una ficha en `/api` de Zenodo, que `robots.txt` excluye.
  - Se consultaron `robots.txt`, `notes.txt` y cinco páginas de texto de football-data.co.uk. Las páginas se pidieron
    al mismo tiempo que `robots.txt`, sin esperar a ver el bloqueo.

  Los datos del proyecto no provienen de esas consultas. El cliente de descargas ya no permite esas rutas.
