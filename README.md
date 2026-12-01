# Víspera

Pronósticos de la Premier League con datos comprobables. Cada pronóstico se cierra a las **18:00 de Londres del día
anterior al partido**. Después, ya no cambia.

> **Solo para mayores de 18 años.** Las probabilidades no garantizan aciertos ni ganancias, y apostar puede hacerte
> perder dinero. **Ningún mercado tiene evidencia suficiente, así que Víspera no recomienda apuestas.**

La pregunta principal es si podemos mejorar las probabilidades del mercado con información disponible antes de decidir.
**Todavía no hay respuesta.** No se encontraron cuotas históricas gratuitas y permitidas para 2019-2024, así que la
comparación con el mercado se hará con las cuotas que se capturen en vivo. Reunir evidencia suficiente puede llevar más
de cinco años.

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
- **Ambos superaron a la frecuencia histórica**, pero eso no demuestra que superen al mercado. No se pudieron comparar
  con él.
- **El log loss de Poisson empeoró**, de 0.9736 en la validación a 1.0250 en la prueba. Su elección fue muy frágil y la
  calibración empeoró el resultado.

[Modelos y resultados](docs/modelos.md) incluye las 36 configuraciones y los resultados negativos.

## Estado

El proyecto está en desarrollo. Esto es lo que funciona:

- **Datos:** 22,168 partidos de Premier y Championship que pasaron los controles. Todos los marcadores de Premier
  coinciden en al menos dos fuentes.
- **Pronósticos piloto:** probabilidades de local, empate y visitante con Elo y la frecuencia histórica. Los valores de
  Elo son fijos y **no se han ajustado ni evaluado**.
- **Comparación de modelos:** 36 configuraciones evaluadas con validación temporal anidada y una prueba única. **La web
  todavía usa el modelo piloto**, no estos modelos.
- **Historial:** detecta cambios e incluye los pronósticos perdidos y retirados. Los pronósticos piloto no cuentan como
  evidencia.
- **Web local:** partidos, análisis de cada partido, historial y estado de los datos. Solo se puede abrir desde tu PC.
- **Créditos de The Odds API:** límites mensuales y una prueba de los mercados disponibles.

Todavía no hay pronósticos de goles o hándicap en la web, comparación con el mercado ni actualización automática. [PROGRESO.md](PROGRESO.md) explica las decisiones, los resultados y el siguiente paso.

## Instalación

Necesitas **Windows 10 u 11**, **Git**, **Python 3.11** y **Node 22**. Se probó con Python 3.11.8, Node 22.22.0 y
Windows 11.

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

Los datos no están en el repositorio. Descárgalos y comprueba que pasen los controles:

```powershell
Set-ExecutionPolicy -Scope Process Bypass   # Solo afecta a esta ventana
.\run.ps1 download                          # Unos 3 minutos: respeta las pausas de cada sitio
.\run.ps1 build
.\run.ps1 season
.\run.ps1 serve
```

Continúa solo si el comando anterior termina sin errores. Después de `serve`, abre <http://127.0.0.1:7171>. Para
cerrar la web, pulsa `Ctrl+C` en PowerShell.

Si las fuentes cambiaron, tus datos pueden ser distintos a los publicados aquí. **Las solicitudes a Wikipedia incluyen el
enlace a este repositorio.** Si usas tu propia copia, cambia `WIKIPEDIA_UA` en `src/plp/sources/http.py`.

## Comandos

Ejecútalos con `.\run.ps1 <comando>`:

| Comando | Qué hace |
|---|---|
| `download` | Descarga los datos históricos originales |
| `build` | Cruza las fuentes y aplica los controles de calidad |
| `season` | Actualiza el calendario y los resultados. Con `--offline`, no descarga datos |
| `validate` | Compara los modelos, solo con datos de desarrollo |
| `freeze` | Fija la configuración. No se puede usar después de la prueba |
| `test --rehearsal` | Ensaya la prueba con datos de desarrollo. **La prueba real ya se usó y no se puede repetir** |
| `forecast` | Guarda los pronósticos de la próxima hora, registra los perdidos y cierra los terminados |
| `today` | Muestra los próximos partidos. Con `--json`, muestra los mismos datos que recibe la web |
| `history` | Comprueba y muestra el historial |
| `serve` | Inicia la web. Usa `--port` para cambiar el puerto |
| `odds-check` | Comprueba los mercados disponibles. **Cuesta hasta 3 créditos** y necesita la clave de [Liga MX](https://github.com/oswa900/liga-mx-predictor), en `../liga-mx-predictor/config/local.properties`. Los demás comandos no la necesitan |

Para guardar un pronóstico, ejecuta `season` y después `forecast` **durante la hora anterior al cierre**. Si no lo haces,
el pronóstico quedará como perdido la próxima vez que uses `forecast`.

## Pruebas

```powershell
.\.venv\Scripts\python -m pytest              # 376 pruebas, sin internet
.\.venv\Scripts\python -m pytest -m browser   # 19 pruebas con Microsoft Edge; primero compila la web
```

Antes de hacer un commit, activa los controles con `git config core.hooksPath .githooks`. Revisan la identidad, los
archivos, las claves y los datos personales. **La identidad permitida es la del autor de este repositorio.** Para usar
otra, cambia `NAME` y `EMAIL` en `scripts/check_repo.py`.

## Documentación

- [Datos](docs/datos.md): fuentes, permisos, controles, licencias y limitaciones.
- [Modelos y resultados](docs/modelos.md): validación, prueba única, resultados negativos y limitaciones.
- [Protocolo](docs/protocolo.md): reglas de evaluación, fijadas antes de entrenar.
- [Progreso](PROGRESO.md): decisiones, comprobaciones y siguiente paso.

## Fuentes y licencias

- [openfootball](https://github.com/openfootball/england) (CC0).
- [Wikipedia](https://en.wikipedia.org/) (CC BY-SA 4.0).
- [football-charts](https://doi.org/10.5281/zenodo.23348754) (CC BY 4.0).
- *Football data provided by the Football-Data.org API*.
- [The Odds API](https://the-odds-api.com/).
- Tipografía [Archivo](web/public/fonts/OFL.txt) (SIL Open Font License 1.1).

Cada fuente tiene sus propias condiciones; consulta la [guía de datos](docs/datos.md#licencias).

El código todavía no tiene una licencia de software: se puede consultar, pero no hay un permiso general para
reutilizarlo. Este es un proyecto independiente, sin relación con la Premier League ni con los clubes.
