# Arquitectura

- [Vista general](#vista-general)
- [Estructura](#estructura)
- [Dependencias](#dependencias)
- [Flujo automático](#flujo-automático)
- [Protección contra la fuga de datos](#protección-contra-la-fuga-de-datos)
- [Historial y capturas](#historial-y-capturas)
- [API local](#api-local)
- [Seguridad y privacidad](#seguridad-y-privacidad)
- [Pruebas](#pruebas)
- [Cómo hacer cambios](#cómo-hacer-cambios)

## Vista general

```mermaid
flowchart LR
    OF[openfootball] & WK[Wikipedia] & FC[football-charts] --> RAW[Originales]
    RAW --> Q[Cruce y controles]
    Q --> DEV[(Desarrollo)]
    Q --> SEALED[(Reservados)]
    DEV --> V[Validación]
    V --> FROZEN[Configuración fijada]
    FROZEN & DEV & SEALED --> TEST[Prueba única, ya usada]
    FDO[football-data.org] & WK2[Wikipedia actual] --> S[Temporada confirmada]
    OF -.->|comprueba los resultados que tiene| S
    DEV & SEALED & S & FROZEN --> MODEL[Modelo en vivo]
    ODDS[The Odds API] --> CAP[Capturas piloto]
    MODEL & CAP --> H[(Historial)]
    MODEL & CAP & H & S --> SERVICE[Servicio]
    SERVICE --> CLI[Consola]
    SERVICE --> API[API local] --> WEB[Web]
```

La consola y la web usan el mismo servicio, así que muestran los mismos valores. El servicio **solo lee**. Las
actualizaciones usan un bloqueo entre procesos.

## Estructura

```text
premier-league-predictor/
├── config/          Equipos, protocolo, configuración fijada, piloto y deducciones
├── docs/            Guías e imágenes
├── reports/         Calidad, validación y prueba, sin resultados por partido
├── scripts/         Control del repositorio y creación de la guía de modelos
├── src/plp/
│   ├── sources/     Descargas y lectura de las fuentes
│   ├── data/        Originales, equipos, cruce, controles y versiones
│   ├── models/      Referencias, modelos, variables y matrices de marcadores
│   ├── evaluation/  Protocolo, métricas, validación, selección y prueba
│   ├── markets/     Cuotas, margen y liquidación
│   ├── live/        Temporada, créditos, capturas, modelo, historial y automatización
│   ├── api/         Servicio y servidor local
│   └── cli.py       Comandos
├── web/             Web con TypeScript y Preact
├── tests/           Pruebas con datos inventados
├── run.ps1          Comandos y tarea de Windows
└── Vispera.cmd      Abre la web con doble clic
```

Git ignora `data/`, `models/`, `logs/`, `web/dist/` y `reports/private/`.

| Archivo | Responsabilidad |
|---|---|
| `sources/http.py` | Limita los sitios y rutas, respeta `robots.txt` en Wikipedia y Zenodo, y controla las pausas |
| `data/rawstore.py` | Guarda cada original una sola vez y comprueba su huella |
| `data/reconcile.py` | Cruza las fuentes y aplica los umbrales |
| `data/builds.py` | Separa desarrollo y prueba, y activa una versión solo si pasa los controles |
| `evaluation/protocol.py` | Rechaza el protocolo si cambió |
| `evaluation/walkforward.py` | Calcula los pronósticos en orden cronológico y los calibra solo con datos anteriores |
| `evaluation/final_test.py` | Registra el uso antes de abrir los datos reservados e impide repetir la prueba |
| `live/production.py` | Entrena, comprueba, activa y recupera versiones del modelo fijado |
| `live/credits.py`, `live/oddsapi.py` | Reservan créditos y hacen un solo intento con costo |
| `live/captures.py` | Decide cada captura y registra las fallidas y perdidas |
| `live/forecast.py` | Aplica D−2, guarda los pronósticos a tiempo y cierra los resultados |
| `live/ledger.py` | Detecta cambios en el historial |
| `live/backup.py` | Copia `data/live` en una carpeta nueva y comprueba la copia |
| `live/tick.py` | Ejecuta cada paso por separado y guarda su estado |

Los originales, los informes y las configuraciones son archivos. SQLite guarda los partidos procesados y los créditos. El
historial usa JSONL encadenado, y los modelos usan JSON. No hace falta un servidor de base de datos.

## Dependencias

| Dependencia | Motivo |
|---|---|
| NumPy y SciPy | Cálculos, optimización y modelos propios |
| scikit-learn | Regresión logística, Naive Bayes y boosting para la validación. Incluye `threadpoolctl`, que limita los hilos |
| FastAPI y Uvicorn | Servidor local |
| httpx | Descargas con tiempo de espera y respuestas inventadas en las pruebas |
| tzdata | Zonas horarias. Windows no incluye los datos que necesita `zoneinfo` |
| Preact | Interfaz pequeña que muestra los textos sin interpretarlos como HTML |
| TypeScript y Vite | Comprobación de tipos y compilación de la web |
| pytest y Playwright | Pruebas. Playwright usa el Edge instalado |

Las dependencias de Python tienen versión y huellas en los archivos `.lock`. `npm ci` usa `package-lock.json`, y npm no
ejecuta scripts de instalación. No se usa pandas, porque Smart App Control bloqueó uno de sus archivos. El proyecto no
necesita desactivar esa protección.

## Flujo automático

```mermaid
flowchart TD
    A[Cada 5 minutos] --> B{¿Hay otro proceso escribiendo?}
    B -->|Sí| X[Terminar sin cambios]
    B -->|No| C[Actualizar la temporada, si corresponde]
    C --> D[Cargar y comprobar los datos]
    D --> E[Actualizar el modelo, si hace falta]
    E --> F[Hacer las capturas de esta hora]
    F --> G[Guardar los pronósticos que se cierran]
    G --> H[Registrar perdidos, retirados y resultados]
    H --> I[Calcular la próxima captura]
```

- **Cada paso es independiente.** Si falla uno, los demás continúan con los datos válidos. Si los datos no se pueden
  cargar, se detienen los pasos que dependen de ellos. El estado se guarda después de cada paso.
- Si falla la temporada, sigue activa la anterior. Un pronóstico con datos incompletos o un modelo atrasado lo indica.
- Si falla el modelo, sigue activo el anterior. Un modelo dañado no se reemplaza automáticamente.
- Si el historial está dañado, las capturas se detienen **antes de gastar créditos**.
- Las descargas sin costo se pueden reintentar. **Las consultas con costo no.**

## Protección contra la fuga de datos

1. **D−2:** para un partido con fecha de Londres D, se usan resultados hasta D−2. La validación, la prueba y el flujo en
   vivo usan la misma regla.
2. **Desarrollo y prueba separados:** `load_dev` nunca abre los partidos desde el 01/08/2024. Una prueba revisa qué
   módulos pueden usar los datos reservados: `data/builds.py`, `evaluation/final_test.py` y `live/forecast.py`. El
   último solo actualiza el modelo en vivo y no calcula métricas.
3. **Sin información futura:** las pruebas cambian resultados desde D−1 y comprueban que los pronósticos, las variables y
   la calibración no cambien. También cambian datos anteriores para comprobar que la prueba sí los detecta.
4. **Cierre:** la hora se consulta otra vez justo antes de guardar. Si el cálculo termina tarde, no se guarda el
   pronóstico.
5. **Precio:** un pronóstico solo puede usar la captura de decisión de su fecha, recibida antes del cierre. Las capturas
   de referencia no se usan como precio del pronóstico.

La prueba usa las huellas del protocolo, los datos, el código, la validación y la configuración. Todo tenía que estar en
GitHub antes de empezar. El modelo en vivo comparte el código de la prueba, y una prueba automática comprueba que sus
pronósticos coincidan.

## Historial y capturas

El historial de `data/live/history/` solo permite agregar registros. Cada uno incluye la huella SHA-256 del anterior. La
cantidad de registros y la última huella también se guardan en otro archivo.

Esto permite detectar ediciones, eliminaciones y cambios de orden, incluso en los últimos registros. Si hay un corte, se
puede recuperar el último registro completo. **No protege si alguien modifica ambos archivos**, y no hay una copia
externa para compararlos.

| Registro | Significado |
|---|---|
| `capture_started` | Se guarda antes de la consulta, para no repetirla después de un corte |
| `capture`, `capture_failed`, `capture_missed` | Captura correcta, fallida o perdida |
| `forecast` | Pronóstico, datos, modelo y, si existe, captura de decisión |
| `missed`, `withdrawn` | Pronóstico perdido o retirado, por ejemplo, porque cambió la fecha |
| `result` | Resultado confirmado. Una corrección agrega otro registro |

Primero se guarda la respuesta original de las cuotas y después se analiza. Así, si cambia el formato, no se pierde una
respuesta pagada. La reserva de créditos se guarda en SQLite antes de cada consulta con costo.

Todos los pronósticos tienen `"evaluable": false`. **Esta versión no permite marcarlos como evidencia.**

## API local

La API es para esta web y puede cambiar entre versiones.

| Ruta | Respuesta |
|---|---|
| `GET /api/home` | Portada |
| `GET /api/matches/{local}-{visitante}` | Partido pendiente, pronóstico y cuotas |
| `GET /api/calendar` | Partidos de la temporada |
| `GET /api/forecasts` | Opciones de los próximos partidos |
| `GET /api/table`, `/api/teams`, `/api/teams/{id}` | Tabla y equipos |
| `GET /api/history` | Pronósticos y capturas |
| `GET /api/performance` | Validación y prueba |
| `GET /api/status` | Datos, modelo, créditos y errores |
| `GET /api/session` | Token para las acciones |
| `GET /api/update` | Estado de la actualización manual |
| `POST /api/update` | Inicia una actualización |
| `POST /api/simulate` | Simula un partido con `{"home": "arsenal", "away": "chelsea"}` |

Los errores usan el formato `{"error": "mensaje"}`:

| Código | Motivo |
|---|---|
| `400` | Solicitud no válida |
| `403` | Servidor, origen o token no permitido |
| `404`, `405` | No existe o no se permite ese método |
| `409`, `429` | Ya hay una actualización manual en curso o todavía hay que esperar |
| `411`, `413`, `415` | Falta el tamaño, la solicitud es demasiado grande o no es JSON |
| `503` | Faltan datos, el modelo o la web compilada, o alguno no es válido |
| `500` | Error interno, sin detalles privados |

`409` solo detecta las actualizaciones de esta ventana. Si la tarea de Windows ya está actualizando, la respuesta es
`202`; después, `GET /api/update` indica que otro proceso la está usando.

## Seguridad y privacidad

- **Solo acceso local:** el servidor escucha en `127.0.0.1`. No tiene usuarios ni contraseñas. No cambies la dirección ni
  lo expongas a una red.
- **Otros sitios:** se comprueban `Host`, `Origin` y `Sec-Fetch-Site`, y no se usa CORS. Las acciones también necesitan
  un token nuevo cada vez que se inicia el servidor, JSON y un máximo de 4 KB.
- **Contenido:** la CSP solo permite scripts y estilos propios. La web no carga recursos externos, y los textos se
  muestran sin interpretarlos como HTML.
- **Claves:** solo se leen en memoria y nunca llegan al navegador. Los errores propios no las incluyen. Los registros de
  `httpx` están desactivados porque podrían mostrar una URL con la clave.
- **Datos personales:** las solicitudes no incluyen nombres ni correos. El enlace al repositorio solo se envía a
  Wikipedia.
- **Git:** antes de cada commit y cada subida, los controles revisan los archivos, el contenido y todo el historial. Las
  reglas detectan formatos conocidos y las claves locales, pero **no pueden detectar cualquier dato privado**. Revisa
  también `git diff --cached`.

## Pruebas

```powershell
.\.venv\Scripts\python -m pytest
cd web
npm run build
cd ..
.\.venv\Scripts\python -m pytest -m browser
```

Las pruebas normales bloquean internet. Cada prueba usa una carpeta temporal con datos inventados. Las de Edge usan el
servidor y el navegador reales.

| Archivo | Qué comprueba |
|---|---|
| `test_base.py` | Claves, archivos, bloqueo y control de Git |
| `test_sources.py`, `test_data.py`, `test_season.py` | Permisos, pausas, lectura, cruce, horarios, controles y separación de datos |
| `test_protocol.py`, `test_models.py` | Protocolo, técnicos, métricas, modelos, variables y fuga de datos |
| `test_validation.py`, `test_final.py` | Validación anidada, selección, reproducibilidad y prueba única |
| `test_odds.py`, `test_markets.py`, `test_credits.py` | Cuotas, márgenes, líneas de cuartos, devoluciones y créditos |
| `test_production.py`, `test_live.py` | Modelo en vivo, activación, capturas, cortes, recuperación y fin de semana simulado |
| `test_tools.py` | Copias de seguridad, restauración y apertura de la web |
| `test_flow.py` | Historial, servicio, API y seguridad |
| `test_browser.py` | Todas las páginas en Edge, filtros, simulador, **Actualizar**, errores, teclado, contraste, cuatro tamaños y ambos temas |

`helpers.py` contiene los datos inventados que comparten varias pruebas. El día simulado incluye cuotas, valor simulado,
cierres y resultados, y nunca usa el historial real. La prueba de contraste no revisa el texto de las gráficas SVG.

## Cómo hacer cambios

1. Activa los controles con `git config core.hooksPath .githooks`. Solo permiten la identidad de Git del autor; para usar
   otra, cambia `NAME` y `EMAIL` en `scripts/check_repo.py`.
2. Agrega una prueba para cada error que corrijas.
3. **No cambies `reports/test.json`, `reports/test_usage.json` ni `config/frozen.json`.**
4. El protocolo está bloqueado. Una versión nueva debe publicarse antes de entrenar y usar **partidos nuevos** para su
   prueba.
5. Si cambias `models`, `evaluation`, `data`, `sources/parsers.py`, `sources/managers.py`, `fsio.py` o
   `requirements.lock`, las huellas ya no corresponderán a las de la prueba. Documenta el motivo, repite la validación
   por separado y comprueba si cambian los resultados. **Esto no permite repetir la prueba.** Conserva el informe
   original: `validate` lo reemplaza.
6. Si cambias la web, vuelve a compilarla y ejecuta las pruebas de Edge. Revisa también las capturas.
7. Actualiza las guías y comprueba las cifras con `scripts/make_model_docs.py --check`.
8. Revisa los cambios y ejecuta `scripts/check_repo.py --history` antes de subirlos.

La tarea de Windows usa los archivos de esta carpeta. **Elimínala antes de hacer cambios grandes** y créala otra vez
después de probarlos.
