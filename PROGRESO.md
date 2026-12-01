# Progreso

Este archivo permite continuar el proyecto en otra sesión. Se actualiza al terminar cada fase.

## Estado

| Fase | Estado |
|---|---|
| 0. Base | **Terminada** (30/11/2026) |
| 1. Datos | **Terminada** (30/11/2026) |
| 2. Flujo completo | **En pausa: falta aprobar el diseño visual**. La web no se ha empezado a programar |
| 3. Protocolo y modelos | Pendiente |
| 4. Prueba de resultados (una sola vez) | Pendiente. **No se ha usado** |
| 5. Mercado en vivo | Pendiente |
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
  de Python cargaron bien. **Aún no se ha comprobado** si bloquea las herramientas de Node o el navegador de Playwright.

- **Wikipedia sin API (30/11/2026):** `robots.txt` excluye `/w/`, donde está `api.php`. Solo se descargan artículos
  normales, de uno en uno y con 5 segundos entre solicitudes. Se autorizó incluir el enlace a este proyecto en la
  identificación (`User-Agent`), **solo para Wikipedia**.
- **Rutas cortas (30/11/2026):** una prueba superó el límite de 260 caracteres de Windows. Los originales se guardan en
  `objects/<huella>`, y sus nombres están en `manifest.jsonl`.
- **Registros de `httpx` desactivados:** pueden mostrar URLs completas, y la clave de The Odds API va en la URL.
- **Championship:** football-charts sirve como segunda fuente de 2023-24 a 2025-26.

## Comprobaciones

- **football-data.org:** `GET /v4/competitions/PL` respondió 200 con la clave local y mostró la temporada 2026-27,
  jornada 13. El plan gratis permite 10 consultas por minuto, según sus políticas. Permite las temporadas 2023-24 a
  2025-26; 2022-23 respondió 403. Las consultas por club incluyen la Champions. **Falta medir el retraso.**
- **The Odds API:** solo se hicieron consultas sin costo (`/sports` y `/events`). La liga es `soccer_epl`. La cuenta tenía
  6 créditos usados y 494 disponibles. Después se hizo **una prueba de 3 créditos**: los tres mercados están disponibles
  en `eu`. La cuenta quedó con 9 usados y 491 disponibles. **Este proyecto ha gastado 3.** Solo 13 de los 20 partidos
  cumplían el mínimo para evaluar el hándicap en líneas de media unidad.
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

## Comandos

Desde la carpeta del proyecto, en PowerShell:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python -m pip install --require-hashes -r requirements.lock -r requirements-dev.lock
git config core.hooksPath .githooks                       # Activa los controles de cada commit
.\.venv\Scripts\python -m pytest                          # Pruebas sin internet

$env:PYTHONPATH = 'src'                                  # Necesario en cada ventana para los comandos plp
.\.venv\Scripts\python -m plp download                  # Descarga los originales históricos (unos 3 minutos)
.\.venv\Scripts\python -m plp build                     # Cruza los datos y aplica los controles
.\.venv\Scripts\python -m plp season                    # Actualiza la temporada actual (--offline: sin descargar)
.\.venv\Scripts\python -m plp odds-check                # CUESTA hasta 3 créditos. No hace falta repetirlo

.\.venv\Scripts\python scripts\check_repo.py --history    # Revisa el próximo commit y el historial
```

Las claves van en `config/local.properties` (Git lo ignora). Usa `config/local.properties.example` como guía. La clave
de The Odds API se lee desde Liga MX y no se copia.

## Siguiente paso

**Esperar la aprobación del diseño.** La propuesta, "Víspera", está en `reports/private/propuesta/` y no se sube a Git.
Incluye la portada y un partido, en computadora y celular, y en modo claro y oscuro. Los partidos y horarios son reales;
las probabilidades, las cuotas y los datos que influyen son inventados y están marcados como ejemplo.

- **Idea:** la portada destaca el cierre de los pronósticos y agrupa los partidos por hora de inicio.
- **Colores:** local en azul, empate en gris y visitante en naranja. El azul y el naranja pasaron el validador de
  daltonismo en ambos temas. El texto y los porcentajes también identifican cada resultado.
- **Tipografía:** Archivo 5.3.0, con licencia OFL-1.1. Si se aprueba, se guardará en el proyecto con su licencia, sin
  servicios externos.
- **Comprobado en Edge:** las 8 capturas no tuvieron errores de JavaScript ni contenido fuera de la pantalla. **No se
  probaron los clics.**
- **Por corregir al programar la web:** en la gráfica de cuotas, la etiqueta 1.46 cruza una línea de la cuadrícula.

Si se aprueba, el siguiente paso es crear el primer flujo completo con la frecuencia histórica y Elo. También hay que
comprobar si Smart App Control permite usar las herramientas de Node.
