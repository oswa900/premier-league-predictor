# Guía de uso

- [Instalación](#instalación)
- [Primera ejecución](#primera-ejecución)
- [Web](#web)
- [Cómo leer un pronóstico](#cómo-leer-un-pronóstico)
- [Actualización automática](#actualización-automática)
- [Comandos](#comandos)
- [Modelo en vivo](#modelo-en-vivo)
- [Copias de seguridad](#copias-de-seguridad)
- [Solución de problemas](#solución-de-problemas)

> **Solo para mayores de 18 años.** Víspera no recomienda apuestas ni cuánto apostar, no crea combinadas y no apuesta
> por ti. Apostar puede hacerte perder dinero.

## Instalación

Necesitas Windows 10 u 11, Git, Python 3.11 y Node 22. Se probó en Windows 11 con Python 3.11.8 y Node 22.22.0.

**Usa una carpeta con una ruta de 120 caracteres o menos.** Puede incluir espacios y acentos. Si es más larga, la
instalación puede superar el límite de 260 caracteres de Windows.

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

| Clave | Dónde se guarda | Para qué se usa |
|---|---|---|
| [football-data.org](https://www.football-data.org/), plan gratis | `config/local.properties`, en `FOOTBALL_DATA_ORG_KEY` | Calendario y resultados |
| [The Odds API](https://the-odds-api.com/), plan gratis | `../liga-mx-predictor/config/local.properties`, en `THE_ODDS_API_KEY` | Cuotas. Se comparte con [Liga MX](https://github.com/oswa900/liga-mx-predictor) y no se copia |

Git ignora `config/local.properties`. Sin la clave de The Odds API, las capturas de cuotas fallan, pero lo demás
funciona. **Si una clave se publica o se comparte, cámbiala.**

football-data.org no es football-data.co.uk. Este proyecto no usa el segundo sitio.

Las solicitudes a Wikipedia incluyen el enlace a este repositorio. Si usas tu propia copia, cambia `WIKIPEDIA_UA` en
`src/plp/sources/http.py`.

## Primera ejecución

```powershell
Set-ExecutionPolicy -Scope Process Bypass   # Solo afecta a esta ventana
.\run.ps1 download                          # Unos 3 minutos: respeta las pausas de cada sitio
.\run.ps1 build
.\run.ps1 update
.\run.ps1 serve
```

Continúa solo si el comando anterior termina sin errores. Después abre <http://127.0.0.1:7171>. Para cerrar la web, pulsa
`Ctrl+C` en PowerShell.

**La próxima vez, haz doble clic en `Vispera.cmd`.** Inicia la web y abre el navegador. Si Víspera ya está abierta, solo
abre el navegador. Deja esa ventana abierta mientras usas la web. Para cerrar Víspera, cierra la ventana; la tarea
automática sigue funcionando. Puedes crear un acceso directo, pero no muevas `Vispera.cmd` fuera del proyecto.

Las fuentes pueden haber cambiado desde la prueba. En ese caso, `build` puede crear otra versión de los datos. La web
puede usarla, pero `validate` se detiene si no es la versión del protocolo. Los resultados de la prueba publicados no
cambian.

## Web

| Sección | Contenido |
|---|---|
| **Partidos** | Próximo cierre, partidos de los próximos 14 días y explicación de los términos |
| **Partido** | Probabilidades, incertidumbre, marcadores, mercados, cuotas guardadas, datos que influyen y últimos partidos |
| **Calendario** | Toda la temporada, con filtros por mes y equipo |
| **Pronósticos** | Las listas "Más probables" y "Valor simulado", con filtros. **Ninguna es una recomendación** |
| **Tabla** | Clasificación con resultados confirmados |
| **Equipos** | Posición, puntos, y ataque y defensa según el modelo. Cada equipo tiene su propia página |
| **Simulador** | Partido hipotético. No se guarda en el historial |
| **Historial** | Aciertos, fallos, pronósticos perdidos y retirados, y capturas de cuotas |
| **Rendimiento** | Validación y prueba única |
| **Datos** | Última actualización, modelo, créditos, fuentes y errores |

- **Horarios:** se muestran en la hora del centro de México y la de Londres. Los horarios sin confirmar aparecen como
  "Por confirmar". **Las fechas de los partidos son las de Londres.**
- **Actualizar** descarga los resultados y actualiza el modelo, los pronósticos y el historial. **No adelanta ni repite
  capturas.** Si se usa durante el horario de una captura pendiente, puede hacerla. Cada captura cuesta unos 3 créditos.
  Hay que esperar 5 minutos entre actualizaciones manuales. Si cierras la web, también se interrumpe una actualización
  iniciada con el botón.
- **La página se vuelve a cargar cada minuto.** Si falla la conexión, conserva los últimos datos y muestra el error.
- **Solo funciona en tu PC.** Otros dispositivos no pueden abrirla.

La tabla desempata por diferencia de goles y goles a favor. Si continúa el empate, usa el orden alfabético, así que
**puede ser distinta a la oficial**. Las deducciones de puntos se agregan a `config/deductions.csv`, con su fecha y
fuente:

```text
season,team,points,day,source
2026-27,id_del_equipo,puntos_que_se_restan,AAAA-MM-DD,https://enlace-a-la-fuente
```

Los identificadores están en la columna `id` de `config/teams.csv`. Al 30/11/2026, la revisión de Wikipedia consultada no
mostraba deducciones para esta temporada.

## Cómo leer un pronóstico

1. **Vista previa:** puede cambiar hasta el cierre.
2. **Guardado:** se guardó durante la hora anterior al cierre y ya no cambia.
3. **Sin pronóstico:** no se guardó a tiempo. **No se calcula después.**

El cierre es a las **18:00 de Londres del día anterior al partido**. Solo se pueden usar resultados hasta **dos días
antes del partido**. Si faltan datos, la página lo indica.

| Dato | Significado |
|---|---|
| **Probabilidad** | Si la apuesta puede devolverse, compara la parte ganada con la perdida y no cuenta la devuelta. Las tres partes se muestran por separado |
| **Incertidumbre** | Banda del 90%. Sale de ajustar el modelo 200 veces más, con fechas remuestreadas. **No mide el azar del partido ni otros errores del modelo** |
| **Mercado** | Mediana de las probabilidades sin margen, calculadas con el método de potencia. Necesita al menos 5 casas para 1X2, y 3 casas con la misma línea para goles o hándicap. La página lo compara en 1X2; si falta, usa la frecuencia histórica |
| **Cuota justa** | Cuota con un valor esperado de cero, sin margen de seguridad |
| **Cuota mínima** | Incluye los márgenes del protocolo. En opciones sin devolución, es `1.03 / (0.98 × probabilidad)`. Se redondea hacia arriba. **No es una recomendación** |
| **Cuota mostrada** | Precio de Pinnacle, con la hora que indica The Odds API. Podría llegar con retraso, y **puede que no puedas apostar ahí** |
| **Valor esperado** | Simulación con la cuota mostrada, sin el margen de seguridad e incluidas las devoluciones. En una vista previa, solo se calcula si la captura tiene 2 horas o menos |
| **Cumple** (en Pronósticos) o **Valor simulado** (en el partido) | El valor es de 3% o más después de aplicar el margen de seguridad de 0.98. **No significa que la apuesta esté recomendada** |
| **Datos que influyen** | Cuánto cambia el cálculo sin un dato. Son asociaciones, no causas, y no se deben sumar |

**Todos los mercados están en "sin evidencia"**, porque el modelo no superó la prueba de resultados. Una probabilidad
alta tampoco significa que haya valor.

## Actualización automática

Puedes crear una tarea de Windows para tu usuario:

```powershell
.\run.ps1 install-task
.\run.ps1 task-status
.\run.ps1 uninstall-task
```

La tarea `Vispera-PremierLeague-Update` revisa cada 5 minutos si hay algo que hacer. No abre ventanas ni usa permisos de
administrador. **La PC debe estar encendida, con tu sesión iniciada y sin suspenderse.** La tarea no enciende ni
despierta la PC. Si la PC está suspendida durante todo el horario de una captura, esa captura se pierde. La tarea no
cambia la de Liga MX. Si mueves el proyecto, vuelve a ejecutar `install-task`.

| Acción | Cuándo |
|---|---|
| **Resultados y calendario**, sin costo | Cada 12 horas. También antes de un cierre, si la última descarga tiene 2 horas o más, y cada hora cuando falta un resultado. Los errores tienen una pausa antes de reintentar |
| **Modelo**, sin costo | Cada día de Londres o cuando cambian los resultados confirmados |
| **Cuotas para la decisión**, unos 3 créditos | Una vez, de 17:00 a 17:55 de Londres, el día anterior a los partidos con hora confirmada |
| **Cuotas de referencia**, unos 3 créditos | Una vez, entre 15 y 5 minutos antes de cada horario de inicio confirmado. Primero se apartan los créditos para las decisiones del mes y las pruebas |
| **Pronósticos**, sin costo | De 17:00 a 18:00 de Londres, el día anterior al partido |
| **Historial**, sin costo | En cada revisión. Los resultados necesitan dos fuentes que coincidan |

De 17:00 a 17:55 de Londres suelen ser las **11:00 a 11:55 en México durante el invierno británico** y las **10:00 a 10:55
durante el verano británico**. El programa calcula los cambios de horario.

- **Si falla una captura con costo, no se repite**, porque podría haberse cobrado. Si la PC se apaga durante la
  consulta, tampoco se repite.
- **Si la PC está apagada, la captura se registra como perdida** y nunca se completa después.
- Si no hay cuotas, el pronóstico se guarda sin ellas.
- La tarea y los comandos que escriben usan el mismo bloqueo, así que no pueden cambiar los datos a la vez.
- Los errores están en la página **Datos** y en `logs/vispera.log`. Los registros no incluyen claves ni las URLs que las
  contienen.

El límite es de **200 créditos por mes UTC** para este proyecto, incluidos 10 reservados para pruebas. Ninguna consulta
de Víspera puede llevar el total de la cuenta por encima de **440**. **Víspera no puede controlar cuánto gasta Liga MX.**
Consulta las [reglas de créditos](datos.md#cuotas-y-créditos).

## Comandos

Usa `.\run.ps1 <comando>`. Con `--help` puedes ver todas las opciones. `install-task`, `task-status` y `uninstall-task`
solo funcionan desde PowerShell.

| Comando | Qué hace |
|---|---|
| `serve` | Inicia la web. Usa `--open` para abrir también el navegador y `--port` para cambiar el puerto |
| `backup <carpeta>` | Crea y comprueba una [copia de seguridad](#copias-de-seguridad) |
| `today` | Muestra los próximos partidos. Con `--json`, devuelve los mismos datos que usa la portada |
| `history` | Comprueba el historial y muestra los pronósticos y el total de capturas |
| `update` | Actualiza los datos, el modelo, los pronósticos y el historial. También hace las capturas que correspondan a esa hora. Con `--auto`, solo hace lo que corresponde |
| `rollback` | Vuelve al modelo anterior. Con `--release`, permite que se actualice otra vez |
| `download` | Descarga los originales históricos. Usa `--source` para elegir una fuente |
| `build` | Cruza los originales y aplica los controles |
| `season` | Solo actualiza la temporada. Con `--offline`, no descarga datos |
| `odds-check` | Muestra qué mercados y casas hay. **Cuesta hasta 3 créditos**, y no hace falta para usar Víspera |
| `validate` | Compara los 36 modelos, solo con datos de desarrollo |
| `freeze` | Fijó la configuración. Ya no se puede usar |
| `test --rehearsal` | Ensaya la prueba con datos de desarrollo. Necesita la versión de datos del protocolo |

`test --confirm UNA-SOLA-VEZ` ejecutó la prueba. **Ya se usó, y el programa impide repetirla.**

## Modelo en vivo

El modelo usa la [configuración fijada](../config/frozen.json) antes de la prueba. Solo cambian los datos, nunca su
configuración. Antes de activar una versión, el programa:

1. La entrena con datos hasta la fecha permitida.
2. Comprueba que sus probabilidades sean válidas.
3. La compara con la anterior. Si alguna probabilidad 1X2 de los próximos partidos cambia más de 10 puntos, no la activa.
4. La guarda, la vuelve a cargar y comprueba que dé los mismos pronósticos.

El entrenamiento usa un solo hilo. En la misma PC, los mismos datos dan siempre la misma versión. Otro procesador o
sistema podría cambiar los últimos decimales y, con ellos, el identificador de la versión.

Si falla algo, sigue activa la versión anterior. Los pronósticos hechos con una versión atrasada lo indican.

`rollback` mantiene la versión anterior hasta que uses `rollback --release`. Los pronósticos guardados no cambian, pero
los nuevos indican que se usó una versión anterior.

## Copias de seguridad

`data/live` guarda el historial y el registro de créditos, y **no se puede descargar otra vez**. Para respaldarla, elige
una carpeta fuera del proyecto. Si puedes, usa otro disco:

```powershell
.\run.ps1 backup "D:\Copias de Víspera"
```

- Cada copia usa una carpeta nueva, con la fecha y hora en UTC. **Nunca reemplaza otra copia.**
- Antes de copiar, comprueba el historial y las respuestas originales guardadas. Después, comprueba cada archivo, el
  registro de créditos y el historial copiado. Si algo falla, elimina la carpeta incompleta.
- No permite guardar copias dentro del proyecto ni de un repositorio de Git. **No las publiques**: incluyen datos que no
  se pueden redistribuir.
- Solo incluye `data/live`. No incluye claves, modelos ni las demás carpetas de datos. Puedes volver a descargar los
  datos y crear los modelos, pero las fuentes pueden haber cambiado y el resultado podría ser distinto.
- No es automática. Haz copias con frecuencia.

**Para restaurar una copia:**

1. Ejecuta `.\run.ps1 uninstall-task`. Cierra Víspera y espera a que termine cualquier actualización.
2. Cambia el nombre de `data/live`. **No la borres.**
3. Copia la carpeta del respaldo en `data` y cámbiale el nombre a `live`.
4. Ejecuta `.\run.ps1 history` para comprobar el historial.
5. Abre la página **Datos** y comprueba los créditos. Luego ejecuta `.\run.ps1 install-task`.

> **Una copia antigua no incluye lo que pasó después.** Víspera olvidaría esos pronósticos, capturas y gastos. Si el
> horario de una captura sigue abierto, podría volver a pagarla. El límite de 200 tampoco incluiría los gastos que falten,
> aunque el de 440 de la cuenta sí se comprueba antes de cada gasto. **Después de restaurar, espera a que termine cualquier
> horario de captura abierto antes de instalar la tarea, usar `update` o pulsar Actualizar.** Si faltan gastos de este mes,
> espera al mes siguiente (en UTC).

## Solución de problemas

| Problema | Qué hacer |
|---|---|
| PowerShell no permite usar `run.ps1` | Ejecuta `Set-ExecutionPolicy -Scope Process Bypass` en esa ventana |
| "Falta instalar el proyecto" | Completa la [instalación](#instalación) |
| `pip` muestra "No such file or directory" y menciona "Windows Long Path" | Usa una carpeta con una ruta más corta y repite la instalación |
| "Falta compilar la web" | Ejecuta `npm run build` en la carpeta `web` |
| "Todavía no hay datos válidos" | Ejecuta `download` y después `build` |
| "Falta actualizar la temporada actual" o "Todavía no hay un modelo activo" | Ejecuta `update` y revisa la página **Datos** |
| "Hay otra actualización en curso" | Espera a que termine e inténtalo otra vez |
| La web no carga (`ERR_CONNECTION_REFUSED`) | Haz doble clic en `Vispera.cmd` y deja esa ventana abierta |
| PowerShell no reconoce `.\run.ps1` | Entra primero en la carpeta del proyecto con `cd "ruta\de\premier-league-predictor"` |
| Otro programa usa el puerto 7171 | Ciérralo o usa `.\run.ps1 serve --port 8080` |
| El control de datos falla | Revisa los errores de `build`. Se conserva la versión anterior; no cambies los umbrales |
| Aparece un equipo sin relacionar | Comprueba su identidad en la fuente y agrega el nombre **exacto** a `config/team_aliases.csv` |
| La actualización del modelo se rechaza porque cambió una probabilidad | Revisa los datos nuevos. No cambies el control solo para activarlo |
| "El modelo cambió después de guardarse" | Restaura una copia del archivo, si tienes una. Si no, conserva `models/current.json` en otra carpeta, quítalo de `models` y ejecuta `update`. Se creará un modelo nuevo, pero ya no habrá una versión anterior registrada |
| El historial no es válido | No lo edites. Conserva una copia y [restaura una copia](#copias-de-seguridad) completa de `data/live`, si tienes una |
| Se bloqueó el gasto de créditos | Lee el motivo en **Datos**. No borres `data/live/credits.sqlite`: perderías el registro del gasto |
| Windows bloquea un archivo del programa | No desactives Smart App Control. Revisa qué archivo se bloqueó y busca una alternativa compatible |
| La web muestra una versión anterior | Reinicia `serve` y recarga con `Ctrl+F5` |

Si cancelas tu cuenta de football-data.org, debes retirar sus datos de la web. Antes, elimina la tarea, cierra Víspera y
guarda tu clave en otro lugar si todavía la necesitas. Después, borra `data/operational`. **El historial de
`data/live/history` también contiene fechas y resultados de esa fuente**, y no se puede borrar una parte sin romper la
cadena. Para dejar de mostrar esos datos, tendrías que retirar el historial completo y no volver a abrirlo en Víspera. Las copias de seguridad también contienen
esos datos.
