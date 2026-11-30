# Progreso

Este archivo permite continuar el proyecto en otra sesión. Se actualiza al terminar cada fase.

## Estado

| Fase | Estado |
|---|---|
| 0. Base | **Terminada** (30/11/2026) |
| 1. Datos | Siguiente |
| 2. Flujo completo | Pendiente: el diseño visual debe aprobarse antes de programar la web |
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

## Comprobaciones

- **football-data.org:** `GET /v4/competitions/PL` respondió 200 con la clave local y mostró la temporada 2026-27,
  jornada 13. El plan gratis permite 10 consultas por minuto, según sus políticas. Faltan por probar las temporadas
  anteriores, el retraso y los partidos europeos por club.
- **The Odds API:** solo se hicieron consultas sin costo (`/sports` y `/events`). La liga es `soccer_epl`. La cuenta tenía
  6 créditos usados y 494 disponibles. **Este proyecto ha gastado 0.** Falta comprobar los totales y el hándicap en `eu`.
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

## Comandos

Desde la carpeta del proyecto, en PowerShell:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python -m pip install --require-hashes -r requirements.lock -r requirements-dev.lock
git config core.hooksPath .githooks                       # Activa los controles de cada commit
.\.venv\Scripts\python -m pytest                          # Pruebas sin internet
.\.venv\Scripts\python scripts\check_repo.py --history    # Revisa el próximo commit y el historial
```

Las claves van en `config/local.properties` (Git lo ignora). Usa `config/local.properties.example` como guía. La clave
de The Odds API se lee desde Liga MX y no se copia.

## Siguiente paso

Fase 1: revisar las condiciones pendientes (Wikipedia y Wikidata), descargar los originales, relacionar los equipos por
nombre exacto, cruzar las fuentes y aplicar los controles de calidad.
