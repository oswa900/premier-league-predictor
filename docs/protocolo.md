# Protocolo de evaluación, versión 2

- [Cambios de la versión 2](#cambios-de-la-versión-2)
- [Reglas generales](#reglas-generales)
- [Datos y variables](#datos-y-variables)
- [Modelos](#modelos)
- [Validación temporal anidada](#validación-temporal-anidada)
- [Cómo se elige el modelo](#cómo-se-elige-el-modelo)
- [Métricas e intervalos](#métricas-e-intervalos)
- [Prueba de resultados](#prueba-de-resultados)
- [Prueba en vivo frente al mercado](#prueba-en-vivo-frente-al-mercado)
- [Estados y simulación](#estados-y-simulación)
- [Decisiones tomadas antes de entrenar](#decisiones-tomadas-antes-de-entrenar)

## Cambios de la versión 2

La versión 1 se publicó en el commit `fcbca8b`. **Se reemplazó antes de entrenar, simular o evaluar cualquier modelo.**

1. **Se corrigió una posible fuga de datos.** Para decidir si un clasificador podía usar un indicador, la versión 1
   revisaba toda la temporada que iba a predecir. Las variables de los últimos partidos dependen de resultados de esa
   temporada, así que podían influir en pronósticos anteriores. Ahora solo se revisan los partidos de entrenamiento.
2. **Se aclararon los valores de la simulación bayesiana.** La versión 1 no indicaba con qué nivel de goles ni con qué
   localía se debía simular. Ahora son 0.3 y 0.25, en escala logarítmica. Los demás criterios no cambiaron.

## Reglas generales

Este protocolo se escribió **antes de entrenar o evaluar cualquier modelo**. Los valores exactos están en
[`config/protocol.json`](../config/protocol.json). `config/protocol.lock.json` contiene las huellas SHA-256 de ambos
archivos. El commit que agrega las huellas debe ser anterior a los resultados.

- **Pregunta principal:** ¿podemos mejorar las probabilidades del mercado con información disponible al momento de
  decidir? Solo la prueba en vivo puede responderla, porque no hay cuotas históricas permitidas.
- **Si el protocolo cambia después de ver resultados**, se crea una versión nueva. No hereda la evidencia anterior ni
  puede volver a usar la prueba de resultados.
- **Se publican todas las configuraciones**, incluidas las que empeoran, fallan o no pueden competir. Si la mejor opción
  queda en un límite de la búsqueda, se informa, pero la búsqueda no se amplía.
- **Un error de programación** se puede corregir antes de la prueba de resultados si el código no cumple estas reglas. La
  corrección y su efecto quedan registrados. **No es válido cambiar una regla y decir que es una corrección.**

## Datos y variables

Se usa la versión `adf2d3041010c810` de los datos. El desarrollo solo lee partidos anteriores al **01/08/2024**.

D es la fecha del partido en Londres. La decisión se toma a las 18:00 de Londres de D−1, y **todo dato debe ser de D−2 o
anterior**. Los partidos de un mismo día no influyen entre sí.

Se predicen partidos de Premier. Championship solo ayuda a estimar el nivel de los equipos, sobre todo de los ascendidos.

| Grupo | Variables |
|---|---|
| `base` | Diferencia de Elo (K = 20) y el logaritmo de los goles esperados del local y del visitante, con un Dixon-Coles fijo |
| `form` | Puntos y diferencia de goles por partido en los últimos 6 partidos de cada equipo |
| `venue` | Diferencia de goles del local en sus últimos 6 partidos en casa y del visitante en sus últimos 6 fuera |
| `rest` | Días de descanso de cada equipo, con un máximo de 14, y partidos en los 14 días anteriores. Solo cuenta partidos de liga |
| `promoted` | Si cada equipo ascendió esta temporada |
| `manager` | Si el último nombramiento de técnico de cada equipo ocurrió en los 60 días anteriores al partido y no después de D−2 |

Detalles:

- **Forma y localía:** suman los valores de los últimos 6 partidos y dividen entre el número de partidos más 3. Así, los
  equipos con pocos partidos se acercan a cero. Incluyen Premier y Championship.
- **Descanso:** si no hay partidos anteriores, se usa el máximo.
- **Ascensos:** un equipo es ascendido si no jugó la Premier anterior.
- **Técnicos:** cuentan todos los nombramientos de la tabla de Wikipedia, incluidos los interinos. Una temporada solo se
  usa si al menos el 95% de los cambios tiene equipo y fecha completos. Las 24 temporadas de desarrollo cumplen esta
  regla. La fecha es la del nombramiento y no prueba a qué hora se publicó. La regla D−2 deja un margen.
- **Escala:** la media y la desviación se calculan solo con el entrenamiento. Las variables sin variación no se usan.

**Categorías especiales:** son ascensos, nombramientos recientes y localía de la pandemia.

1. Cada indicador necesita al menos **200 partidos** con valor "sí" en el entrenamiento. Con menos, no se usa.
2. Se calcula cada pronóstico con el indicador encendido y apagado, **sin mirar los resultados**. Si activarlo mueve una
   probabilidad 1X2 más de **5 puntos**, no puede usarse. En los clasificadores, se comprueba cada indicador en todos los
   partidos de **entrenamiento**, nunca en la temporada que se predice. Después se quitan todos los que no cumplen y el modelo se vuelve a entrenar;
   esta comprobación se repite hasta que todos cumplan. En los modelos de goles, se comprueba en cada partido de la
   pandemia y, si no cumple, ese pronóstico usa la localía general.

**Pandemia:** el periodo va del 17/06/2020 al 23/05/2021. Los modelos de goles tienen un efecto de localía separado para
los partidos jugados en esas fechas, estimado con los partidos que ya se habían jugado. El mínimo de 200 partidos incluye
ambas ligas dentro de la ventana de entrenamiento. Los clasificadores reciben este efecto a través de los goles
esperados. Elo no lo separa. Las métricas se publican con y sin estos partidos.

**No compiten:**

- **Viajes:** Wikidata respondió 403, incluso al consultar `robots.txt`.
- **Descanso con Champions:** faltan Europa League, Conference y copas. Por eso, el descanso de muchos clubes sería
  incorrecto.
- **Tiros, xG, árbitro, lesiones, alineaciones, clima y cuotas históricas:** no hay datos históricos permitidos y
  comprobables para todo el periodo.

## Modelos

Hay **36 configuraciones**, y no se puede agregar ninguna. Dentro de cada familia se enumeran de la más simple a la más
compleja.

| Familia | Configuraciones | Cómo funciona |
|---|---:|---|
| Frecuencia | 1 | Frecuencia de cada resultado en los partidos de Premier permitidos, con 1 caso agregado a cada resultado |
| Elo | 3 | K = 15, 20 o 30, con 65 puntos de localía. Una regresión logística (C = 1) convierte la diferencia, incluida la localía, en probabilidades |
| Poisson | 3 | Vida media de 730, 365 o 180 días y desviación de equipo de 0.3 |
| Dixon-Coles | 6 | Vida media de 730, 365 o 180 días, y desviación de equipo de 0.2 o 0.4 |
| Bayesiano jerárquico dinámico | 3 | Desviación del cambio anual de 0.08, 0.15 o 0.25 |
| Regresión logística regularizada | 14 | `base`, `base` con cada uno de los otros cinco grupos por separado, y todos. Cada opción usa C = 0.01 y 0.1 |
| Naive Bayes gaussiano | 1 | Usa todos los grupos. **Es una referencia didáctica y no se puede elegir** |
| Gradient boosting | 4 | `base` o todos los grupos, con 4 u 8 hojas |
| Ensamble | 1 | Media geométrica, con el mismo peso, de `elo-k20`, `dc-h365-s20`, `bayes-q15` y `logit-base-c01`, sin calibrar |

**Actualización:** la frecuencia y los modelos de goles se vuelven a calcular para cada fecha límite. Elo y el modelo
bayesiano se actualizan con cada día de partidos. Las regresiones, Naive Bayes y boosting se entrenan antes de cada
temporada, con partidos de Premier desde 2005-06. Sus variables se calculan para cada partido con su propia fecha límite
D−2. El Dixon-Coles que crea las variables usa una vida media de 365 días y una desviación de 0.3.

**Goles:**

```text
log(goles del local)     = liga + localía + pandemia + ataque local − defensa visitante
log(goles del visitante) = liga + ataque visitante − defensa local
```

- **Peso por antigüedad:** 0.5^(días hasta la fecha límite / vida media). Solo se usan partidos con una antigüedad máxima
  de 5 vidas medias. Las reglas de antigüedad, pesos y proporción de Championship de este apartado solo se aplican a
  Poisson y Dixon-Coles.
- **Valores previos:** el ataque y la defensa tienen media 0 antes de restar el ajuste de Championship. La localía tiene
  media 0.25 y desviación 0.2; el efecto de la pandemia, media 0 y desviación 0.15. Cada liga tiene su propio término,
  con media 0 y desviación 1.
- **Nivel de Championship:** al ataque y a la defensa de cada equipo se les resta la diferencia entre ligas (media 0.2 y
  desviación 0.1), multiplicada por el porcentaje de su peso que corresponde a Championship. Un equipo sin partidos en
  la ventana se trata como un equipo de Championship con ataque y defensa medios.
- **Dixon-Coles:** primero se ajustan los goles con Poisson. Después, `rho` se ajusta entre −0.2 y 0.2 con los mismos
  pesos. Si alguna corrección no es positiva, ese valor de `rho` no es válido.
- **Marcadores:** de 0 a 15 goles por equipo. La matriz se ajusta para que sume 1.

**Modelo bayesiano:** cada equipo tiene un ataque y una defensa que cambian como una caminata aleatoria. Por cada
componente, la varianza aumenta en `desviación anual² × días / 365`. Los equipos empiezan con una desviación de 0.35. Los
que aparecen por primera vez en Championship también empiezan con una diferencia común, que se estima (media 0.2 y
desviación 0.1). Las ligas, la localía y la pandemia tienen los mismos valores previos que en los otros modelos. El
modelo se actualiza cada día con una aproximación de Laplace. El pronóstico incluye la incertidumbre de ambos equipos
hasta el día del partido, con una cuadratura de Gauss-Hermite de 7 × 7.

Antes de competir, el modelo bayesiano debe recuperar valores conocidos en **5 simulaciones** independientes, con 20
equipos y 3 temporadas de ida y vuelta. Los ataques y las defensas iniciales se generan con media 0 y desviación 0.35, y
después cambian con una desviación anual de 0.15. Se usa una sola liga, sin pandemia, con un nivel de goles de 0.3 y una
localía de 0.25. El modelo usa los mismos valores previos que con los datos reales. Se comparan los ataques y las defensas al final, después de restar la media de cada grupo. El promedio de las
correlaciones debe ser de **0.8 o más**, y los intervalos del 90% deben contener entre el **80% y el 97%** de los valores.
Además, todas las actualizaciones deben converger. Si no cumple, la familia no compite. **En ese caso, el ensamble tampoco
compite**, porque no se puede cambiar a sus miembros.

**Clasificadores:** la regresión logística usa penalización L2. Boosting usa una tasa de 0.05, 100 iteraciones, al menos
100 partidos por hoja, L2 = 10, sin parada anticipada y con semilla fija.

**Todos los mercados salen de una misma matriz de marcadores.** Poisson, Dixon-Coles y el modelo bayesiano usan su propia
matriz. Los demás usan la del Dixon-Coles fijo. Se calibran por separado 1X2 y más/menos de 2.5 goles. Después, un ajuste
proporcional iterativo hace que la matriz coincida con ambos mercados con el menor cambio posible. Si no converge, se usa
la matriz original y se informa. En ese caso, **las métricas usan esa matriz original**. El hándicap y los demás
mercados salen de la matriz final.

## Validación temporal anidada

Cada configuración predice, en orden cronológico, todos los partidos de Premier desde 2013-14 hasta 2023-24.

1. **Calibración:** para cada temporada desde 2016-17, se ajusta una temperatura entre 0.5 y 2 con los pronósticos de las
   **tres temporadas anteriores**. Hay una para 1X2 y otra para más/menos de 2.5. Ambas minimizan el log loss.
2. **Selección interna:** para cada temporada externa (de 2019-20 a 2023-24), cada familia elige una configuración con
   las tres temporadas anteriores. Los pronósticos ya están calibrados y solo usan el pasado.
3. **Regla de un error estándar:** entre las configuraciones de cada familia, se busca la de menor log loss 1X2. Después
   se elige **la primera de la lista** cuya diferencia con ella no supere un error estándar. Este error se calcula por
   bloques de fechas, con las diferencias por partido.
4. **Evaluación externa:** la configuración elegida predice la temporada siguiente. Las cinco temporadas miden todo el
   proceso, incluida la elección.

## Cómo se elige el modelo

Las familias se comparan en este orden: frecuencia, Elo, Poisson, Dixon-Coles, bayesiano, regresión logística, boosting
y ensamble. Naive Bayes no se puede elegir. La primera referencia es la frecuencia. Cada familia se compara con la
referencia actual en las cinco temporadas externas y **la reemplaza solo si cumple todo esto**:

1. Su log loss 1X2 es menor por **0.002 o más**.
2. Es mejor en **al menos 4 de las 5 temporadas**.
3. El límite superior unilateral de la diferencia está **por debajo de cero**, con un nivel de error de 0.05/36.
4. El *Reality Check* de White da un valor p de **0.05 o menos**. Compara la mayor mejora, entre todas las
   configuraciones de la familia, con la mayor mejora bajo remuestreo centrado en cero. Usa las cinco temporadas
   externas. El valor p suma un caso al numerador y al denominador. El nivel del punto 3 controla, además, las 36
   configuraciones.

Si ninguna cumple, se mantiene la frecuencia. **Estos criterios son exigentes a propósito:** elegir Elo o la frecuencia es
un resultado válido. Cuando se elige la familia, la configuración final se selecciona con el mismo proceso interno y las
temporadas 2021-22, 2022-23 y 2023-24. Estas mismas temporadas se usan para la calibración final.

**Aporte de cada grupo:** se comparan las regresiones que agregan un grupo con `base`, con el mismo C, en las cinco
temporadas. Se publican las diferencias y los intervalos del 95%. Es un análisis secundario y **no cambia la elección**.

## Métricas e intervalos

- **Principal:** log loss 1X2. También se publican RPS, Brier (la suma de los tres errores cuadráticos), acierto y ECE.
- **ECE:** para cada resultado, se usan 10 grupos del mismo ancho, entre 0 y 1. El error de cada grupo se pondera por su
  cantidad de partidos. Después se promedian los tres resultados. También se publican la pendiente y el intercepto de
  una regresión logística para cada resultado.
- **Goles:** log loss, Brier y ECE de más/menos de 2.5, más/menos de 1.5, más/menos de 3.5 y ambos anotan, y log loss del
  marcador exacto. Se comparan con la frecuencia histórica permitida. El hándicap se evalúa en las líneas −1.5, −0.5,
  +0.5 y +1.5 del local.
- **Intervalos:** 10,000 remuestreos de **fechas completas de Londres**, con la semilla 20261130. Se usan diferencias
  entre los mismos partidos. Los intervalos son de percentiles y, si no se indica otra cosa, del 95%. También se publica
  un análisis con semanas ISO completas, que no cambia ninguna decisión.
- **Desglose:** en total, por temporada y con y sin la pandemia.

## Prueba de resultados

Se usa **una sola vez**. Incluye 2024-25, 2025-26 y 2026-27 hasta el **20/09/2026**. Ese es el último día con datos de
openfootball y Wikipedia en la versión usada. Los datos de football-data.org no se usan.

1. Se ensaya el código con temporadas de desarrollo.
2. Se guardan la configuración elegida y las huellas de los datos, el código y el protocolo.
3. **Antes de leer los datos reservados**, se registra el intento. Un intento fallido también cuenta.
4. El modelo se actualiza en orden cronológico, con datos hasta D−2. La configuración y las temperaturas no cambian. Los
   clasificadores se vuelven a entrenar antes de cada temporada.

**Hipótesis:** el modelo elegido tiene un log loss 1X2 menor que Elo. Se cumple si el límite superior unilateral del 95%
de la diferencia está por debajo de cero. Elo usa la configuración que elija su familia con el mismo proceso. Si se elige
Elo o la frecuencia, **la hipótesis no se puede cumplir** y ningún mercado podrá llegar a "respaldado" con este
protocolo.

También se publican todas las métricas y la frecuencia histórica. La comparación con el mercado aparece como **no
disponible**. Después, no se ajusta nada con estos resultados.

## Prueba en vivo frente al mercado

Solo cuentan los partidos posteriores a la prueba de resultados y a la fecha en que se fije la versión en vivo. Los
anteriores son piloto.

- **Captura:** entre las 17:00 y las 17:55 de Londres de D−1. El pronóstico debe guardarse antes de las 18:00.
- **Mercado:** se quita el margen de cada casa con el método de potencia y se calcula la mediana de cada opción. Después,
  las probabilidades se ajustan para sumar 1. Los métodos proporcional y de Shin son análisis de sensibilidad. La línea
  principal de hándicap es la que ofrecen más casas válidas; si hay empate, se usa la que tenga las probabilidades más
  cercanas a 50/50 y, si continúa el empate, la menor línea del local.
- **Calidad de las cuotas:** al menos 5 casas para 1X2 y 3 casas con la misma línea para goles y hándicap. Cada cuota debe
  tener 30 minutos o menos y un margen implícito entre 0.97 y 1.20. No se aceptan cuotas *lay*.
- **Mezcla:** `P(marcador) ∝ P_mercado^0.9 × P_modelo^0.1`. La matriz de mercado parte de la matriz del modelo y se ajusta
  a 1X2, más/menos de 2.5 y hándicap con el menor cambio posible. Si no converge o las cuotas no son compatibles, el
  partido no cuenta.
- **Comparación:** la mezcla se compara con el **mercado directo** de cada opción, en el mismo partido, línea y captura.
- **Casos:** en cada mercado, el bloque A incluye los primeros **380** partidos evaluables. El bloque B incluye los N
  siguientes, con **N de 1,570 o más**. N se fija antes del primer partido evaluable, mediante una simulación por
  bloques, y puede subir, pero no bajar.
- **Cálculo inicial de N:** mejora de 0.003, desviación de 0.04 por partido, potencia del 80% y un error del 5% repartido
  entre tres mercados. La desviación real no se conoce.
- **Hándicap:** solo cuentan las líneas de media unidad. Las demás se liquidan y se muestran aparte. En una captura de
  prueba, solo 13 de 20 partidos tenían una línea válida; esa proporción podría cambiar.
- **Criterio de A:** la mezcla tiene un log loss promedio menor que el mercado.
- **Criterio de B:** el límite superior unilateral de la diferencia está por debajo de cero, con la corrección de Holm
  para los tres mercados y un error total del 5%. El cálculo de Holm espera a que los tres mercados completen B.
- **Calibración en A y B:** la ECE de la mezcla no supera la del mercado en más de 0.005. También se publican la pendiente
  y el intercepto.
- **Sin resultados intermedios:** cada bloque se evalúa al completarse. Antes, solo se aplica la regla de pausa. Cualquier
  cambio de modelo, mezcla, precio o apuesta crea otra versión, con A = 0 y B = 0. Reentrenar con la misma configuración
  no crea otra versión.

## Estados y simulación

**Simulación:** usa una sola casa por mercado. Se elige por la cantidad de partidos con cuotas válidas en el piloto, sin
mirar los resultados. Si hay empate, se usa la primera por orden alfabético. Se simula 1 unidad cuando
`probabilidad × cuota × 0.98 − 1 ≥ 0.03`, con un máximo de una opción por mercado y partido. Se elige la de mayor valor;
si hay empate, se usa el orden local, empate, visitante o más, menos. En hándicap, el valor incluye las devoluciones.

**Referencia y CLV:** es la última cuota válida de la misma casa y línea en los 15 minutos anteriores al inicio. **No es
el cierre oficial.** El CLV es el valor de la cuota apostada según la probabilidad de referencia sin margen, menos 1. Si
falta la referencia o cambia la línea, no hay CLV y se registra el motivo.

**Informe:** cantidad de apuestas, ROI, CLV, caída máxima y peor racha, con intervalos por fecha. También se simulan cuotas
1%, 2% y 3% peores. Con una desviación de 1.2 por apuesta, detectar un ROI del 3% requeriría unas 9,900 apuestas, así que
**el ROI por sí solo no demuestra una ventaja**.

| Estado | Criterios |
|---|---|
| **Sin evidencia** | Estado inicial, o falta algún criterio |
| **Experimental** | Se cumplen la prueba de resultados y los criterios de A, pero faltan casos de B |
| **Respaldado** | Se cumplen la prueba de resultados y los criterios de A y B. En B hay al menos **100 apuestas simuladas**, al menos el **80%** tiene una referencia válida, el límite inferior unilateral del CLV medio supera cero con la corrección de Holm, y el ROI con cuotas 2% peores es positivo |

- Solo un mercado "respaldado" puede recomendar una apuesta. Si ninguna opción cumple, aparece **Sin apuesta**.
- Si B termina y falta algún criterio, el mercado vuelve a "sin evidencia".
- Doble oportunidad, otras líneas de goles, ambos anotan y marcador exacto son informativos y permanecen en "sin
  evidencia". Necesitan otro protocolo para cambiar de estado. Los córners y las tarjetas son para la segunda etapa.
- **"Más probable" no significa "con valor".** Para destacar una opción por acierto, debe haber al menos 100 casos del
  mismo tipo y rango de 10 puntos en la validación externa. Su acierto debe superar la frecuencia normal por 5 puntos o
  más, y el límite inferior de Wilson del 95% debe superar esa frecuencia. Esta etiqueta no recomienda apostar.
- **Pausa:** se revisan los últimos 100 partidos evaluables cerrados de cada mercado. Se pausa si el límite inferior
  unilateral del 95% de la diferencia de log loss (mezcla − mercado) supera cero. También se pausa si faltan datos,
  modelo, precio o resultados. La pausa por mal rendimiento solo termina con una versión nueva.

## Decisiones tomadas antes de entrenar

- Antes de escribir este protocolo, ya se conocían los resultados de Liga MX. También se habían visto algunos marcadores
  del periodo de prueba al revisar los formatos. No se usaron para elegir modelos o umbrales.
- `pilot-elo-1` se programó antes del protocolo, pero no se ajustó ni se evaluó. Sus pronósticos no cuentan.
- Las temporadas 2013-14 a 2023-24 son anteriores a este proyecto. Son datos de desarrollo y no demuestran el
  rendimiento futuro.
- Se fijó una sola semilla. Los cálculos usan un hilo por proceso para que el resultado no dependa de la cantidad de
  procesos.
