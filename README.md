# Víspera

[![Pruebas](https://github.com/oswa900/premier-league-predictor/actions/workflows/ci.yml/badge.svg)](https://github.com/oswa900/premier-league-predictor/actions/workflows/ci.yml)

Pronósticos de la Premier League con datos comprobables. Cada pronóstico se cierra a las **18:00 de Londres del día
anterior al partido**. Después, ya no cambia.

> **Solo para mayores de 18 años.** Las probabilidades no garantizan aciertos ni ganancias, y apostar puede hacerte
> perder dinero. **Ningún mercado tiene evidencia suficiente, así que Víspera no recomienda apuestas.**

![Partidos del día con la probabilidad de local, empate y visitante](docs/img/partidos.png)

*Las imágenes usan datos inventados. No muestran pronósticos, cuotas ni resultados reales.*

## Conclusión

La pregunta principal es si podemos mejorar las probabilidades del mercado con información disponible antes de decidir.
**Todavía no lo sabemos:**

- **No hay cuotas históricas** gratuitas y permitidas para 2019-2024. Por eso, el modelo no se pudo comparar con el
  mercado, y no hay ROI ni CLV.
- **El modelo no superó la prueba de resultados**, así que esta versión no puede recomendar apuestas.
- **El piloto en vivo no llegó a recopilar datos.** Las capturas programadas y el guardado de pronósticos funcionan en
  las pruebas con datos inventados, pero la tarea automática se detuvo antes de la primera captura real. Si se reanuda,
  sus partidos tampoco contarán como evidencia.

Comparar el modelo con el mercado necesita un protocolo nuevo, publicado antes de empezar, y partidos nuevos. Con el
tamaño de muestra del [protocolo actual](docs/protocolo.md), tomaría más de cinco temporadas.

## Resultado de la prueba

La prueba se usó **una sola vez**, con 810 partidos de 2024-25 a septiembre de 2026. La configuración se publicó antes.
En log loss, menos es mejor:

| Modelo | Log loss | Acierto |
|---|---:|---:|
| Elo | **1.0209** | **50.5%** |
| Poisson (elegido en la validación) | 1.0250 | 49.0% |
| Frecuencia histórica | 1.0867 | 41.4% |

- **Poisson no demostró ser mejor que Elo.** La diferencia fue de +0.0041, con un intervalo del 95% de −0.0060 a
  +0.0144. El intervalo incluye el cero, así que tampoco se demostró que Elo sea mejor.
- **Como la hipótesis no se cumplió, ningún mercado puede llegar a "respaldado" con esta versión.**
- **Ambos superaron a la frecuencia histórica**, pero eso no demuestra que superen al mercado.
- **El log loss de Poisson empeoró**, de 0.9736 en la validación a 1.0250 en la prueba. Su elección fue muy frágil y la
  calibración empeoró el resultado.

[Modelos y resultados](docs/modelos.md) incluye las 36 configuraciones y los resultados negativos.

## Qué incluye

- **Datos:** 22,168 partidos de Premier y Championship que pasaron los controles. Todos los marcadores de Premier
  coinciden en al menos dos fuentes.
- **Pronósticos informativos:** 1X2, doble oportunidad, goles, ambos anotan, hándicap asiático y marcador exacto. Salen
  del mismo modelo, fijado antes de la prueba.
- **Cada opción:** probabilidad, incertidumbre, cuota justa y cuota mínima. También la cuota de Pinnacle y el valor
  simulado, si hay datos. **La cuota mínima y el valor simulado no son recomendaciones.**
- **Historial:** aciertos, fallos, pronósticos perdidos o retirados, y capturas de cuotas. Detecta cambios en los
  registros.
- **Web local:** calendario, tabla, equipos, simulador, rendimiento y estado de los datos. Solo funciona en tu PC.
- **Copia de seguridad:** un comando copia el historial y el registro de créditos, y comprueba la copia.
- **Actualización:** con un botón, un comando o una tarea opcional de Windows. Cada captura de cuotas con costo se
  intenta **una sola vez**, y las perdidas nunca se completan después.

No hay combinadas, montos recomendados ni apuestas automáticas.

| Partido | Celular, modo oscuro |
|---|---|
| ![Probabilidades, incertidumbre, mercado y marcadores de un partido](docs/img/partido.png) | ![El mismo partido en un celular](docs/img/celular.png) |

## Inicio rápido

Necesitas **Windows 10 u 11**, **Git**, **Python 3.11** y **Node 22**. Se probó con Python 3.11.8, Node 22.22.0 y
Windows 11. Usa una carpeta con una ruta de **120 caracteres o menos**; puede incluir espacios y acentos.

```powershell
git clone https://github.com/oswa900/premier-league-predictor.git
cd premier-league-predictor
py -3.11 -m venv .venv
.\.venv\Scripts\python -m pip install --require-hashes -r requirements.lock -r requirements-dev.lock
Copy-Item config\local.properties.example config\local.properties

cd web
npm ci
npm run build
cd ..
```

Crea una clave gratuita en [football-data.org](https://www.football-data.org/) y agrégala a `config/local.properties`.
Git ignora ese archivo. **No es el mismo sitio que football-data.co.uk**, que este proyecto no usa.

Los datos no están en el repositorio. Descárgalos, aplica los controles y abre la web:

```powershell
Set-ExecutionPolicy -Scope Process Bypass   # Solo afecta a esta ventana
.\run.ps1 download                          # Unos 3 minutos: respeta las pausas de cada sitio
.\run.ps1 build
.\run.ps1 update
.\run.ps1 serve
```

Continúa solo si el comando anterior termina sin errores. Después de `serve`, abre <http://127.0.0.1:7171>. Para cerrar
la web, pulsa `Ctrl+C` en PowerShell. **La próxima vez, haz doble clic en `Vispera.cmd`**: inicia la web y abre el
navegador.

Para respaldar el historial y el registro de créditos, usa `.\run.ps1 backup <carpeta>`. La carpeta debe estar fuera del
proyecto y de cualquier repositorio de Git.

> **`update` puede gastar créditos:** si hay una captura de cuotas pendiente en ese horario, la intenta. Cuesta unos 3
> créditos. Las cuotas necesitan la clave de
> [Liga MX](https://github.com/oswa900/liga-mx-predictor). Sin ella, lo demás funciona y las capturas se guardan como
> fallidas en el historial.

**Las solicitudes a Wikipedia incluyen el enlace a este repositorio.** Si usas tu propia copia, cambia `WIKIPEDIA_UA` en
`src/plp/sources/http.py`.

La [guía de uso](docs/uso.md) explica las claves, la web, la tarea automática, todos los comandos y los problemas
comunes.

## Pruebas

```powershell
.\.venv\Scripts\python -m pytest              # 507 pruebas, sin internet
.\.venv\Scripts\python -m pytest -m browser   # 31 pruebas con Microsoft Edge; primero compila la web
```

Las pruebas usan datos inventados. Incluyen fuga de datos, horarios, métricas, liquidación, créditos, cortes, historial y
un día simulado con cuotas y resultados.

Antes de hacer un commit, activa los controles con `git config core.hooksPath .githooks`. Revisan la identidad, los
archivos, las claves y los datos personales. **La identidad permitida es la del autor de este repositorio.** Para usar
otra, cambia `NAME` y `EMAIL` en `scripts/check_repo.py`.

## Documentación

- [Guía de uso](docs/uso.md): instalación, web, pronósticos, automatización, comandos y problemas comunes.
- [Datos](docs/datos.md): fuentes, permisos, controles, licencias y limitaciones.
- [Modelos y resultados](docs/modelos.md): validación, prueba única, resultados negativos y limitaciones.
- [Protocolo](docs/protocolo.md): reglas de evaluación, fijadas antes de entrenar.
- [Arquitectura](docs/arquitectura.md): diseño, seguridad, API local y cómo hacer cambios.
- [Progreso](PROGRESO.md): decisiones, comprobaciones, errores encontrados y siguiente paso.

## Fuentes y licencias

- [openfootball](https://github.com/openfootball/england) (CC0).
- [Wikipedia](https://en.wikipedia.org/) (CC BY-SA 4.0).
- [football-charts](https://doi.org/10.5281/zenodo.23348754) (CC BY 4.0).
- *Football data provided by the Football-Data.org API*.
- [The Odds API](https://the-odds-api.com/).
- Tipografía [Archivo](web/public/fonts/OFL.txt) (SIL Open Font License 1.1).

Cada fuente tiene sus propias condiciones; consulta la [guía de datos](docs/datos.md#licencias).

El código usa la [licencia MIT](LICENSE). **No cubre los datos de las fuentes ni la tipografía**, que tienen sus propias
condiciones. Este es un proyecto independiente, sin relación con la Premier League ni con los clubes.
