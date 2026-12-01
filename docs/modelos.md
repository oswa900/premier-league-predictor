# Modelos y resultados

<!-- Creado con scripts/make_model_docs.py. No cambies las cifras a mano. -->

- [Conclusión](#conclusión)
- [Prueba de resultados](#prueba-de-resultados)
- [Validación](#validación)
- [Por qué la elección de Poisson es frágil](#por-qué-la-elección-de-poisson-es-frágil)
- [Aporte de las variables](#aporte-de-las-variables)
- [Mercados de goles y hándicap](#mercados-de-goles-y-hándicap)
- [Todas las configuraciones](#todas-las-configuraciones)
- [Limitaciones](#limitaciones)
- [Cómo reproducir los resultados](#cómo-reproducir-los-resultados)

Las fórmulas, las variables y las reglas están en el [protocolo](protocolo.md), que se publicó antes de entrenar. En log
loss, RPS, Brier y ECE, **un valor menor es mejor**. En las diferencias, un valor negativo favorece al primer modelo.

## Conclusión

**El modelo elegido no demostró ser mejor que Elo en la prueba.** Por eso:

- **Ningún mercado puede llegar a "respaldado"** con esta versión. Víspera muestra **Sin apuesta**.
- Poisson y Elo superaron a la frecuencia histórica. Eso **no demuestra que superen al mercado**.
- **No se comparó con el mercado**, porque no hay cuotas históricas permitidas. Todavía no sabemos si podemos mejorarlo,
  y no se puede calcular el ROI ni el CLV de estos partidos.
- **No se ajustará nada con este resultado.** Una versión nueva necesitará otro protocolo y no podrá volver a usar esta
  prueba.

## Prueba de resultados

Se ejecutó **una sola vez**, con 810 partidos del 2024-08-16 al 2026-09-20. La
configuración se publicó antes, en el commit [`d177c1a`](https://github.com/oswa900/premier-league-predictor/commit/d177c1a21b544ccbeb49a6a5803e06ba90d66aa1).
El [registro de uso](../reports/test_usage.json) se creó antes de abrir los datos reservados.

**Hipótesis:** Poisson tiene un log loss 1X2 menor que Elo. El límite superior unilateral del 95% debía ser menor que
cero. Fue de **+0.0128**, así que la hipótesis **no se cumplió**.

| Modelo | Log loss | Sin calibrar | RPS | Brier | Acierto | ECE |
|---|---:|---:|---:|---:|---:|---:|
| Elo | 1.0209 | 1.0184 | 0.2094 | 0.6129 | 50.5% | 0.041 |
| Poisson (elegido) | 1.0250 | 1.0199 | 0.2103 | 0.6155 | 49.0% | 0.047 |
| Frecuencia | 1.0867 | 1.0857 | 0.2324 | 0.6590 | 41.4% | 0.033 |

"Sin calibrar" es el log loss antes de ajustar la temperatura. Las demás métricas incluyen la calibración.

| Comparación | Diferencia | Intervalo del 95% | Intervalo por semanas |
|---|---:|---:|---:|
| Poisson y Elo | +0.0041 | −0.0060 a +0.0144 | −0.0068 a +0.0144 |
| Poisson y frecuencia | −0.0617 | −0.0884 a −0.0355 | −0.0850 a −0.0380 |
| Elo y frecuencia | −0.0658 | −0.0961 a −0.0364 | −0.0919 a −0.0379 |

Poisson y Elo fueron mejores que la frecuencia histórica. Entre ellos, la diferencia **no es concluyente**: el intervalo
incluye el cero, así que tampoco se demostró que Elo sea mejor que Poisson.

Log loss por temporada. La cantidad de partidos está entre paréntesis:

| Modelo | 2024-25 (380) | 2025-26 (380) | 2026-27 (50) |
|---|---:|---:|---:|
| Elo | 0.9920 | 1.0430 | 1.0727 |
| Poisson (elegido) | 0.9998 | 1.0459 | 1.0575 |
| Frecuencia | 1.0862 | 1.0826 | 1.1209 |

2026-27 tiene pocos partidos, así que por sí sola no permite sacar conclusiones.

### Qué pasó con el rendimiento

El log loss empeoró entre la validación y la prueba:

- Poisson: 0.9736 → 1.0250 (+0.0513).
- Elo: 0.9833 → 1.0209 (+0.0377).
- Frecuencia: 1.0701 → 1.0867 (+0.0165).

La frecuencia también empeoró, así que estos partidos pudieron ser más difíciles de predecir. Poisson y Elo empeoraron
más, y **no se investigó la causa**. La validación usó cinco temporadas e incluyó la pandemia.

**Calibrar empeoró los tres modelos en la prueba.** La temperatura de 1X2 de Poisson, 0.864,
hizo más extremas sus probabilidades. Este riesgo se publicó antes de la prueba. La regla no se cambiará después de ver
el resultado.

La siguiente tabla compara las probabilidades con lo que ocurrió. Una pendiente menor que 1 indica que fueron
demasiado extremas. Los valores ideales son 0 y 1:

| Modelo y resultado | Intercepto | Pendiente |
|---|---:|---:|
| Elo: Visitante | −0.040 | 0.772 |
| Elo: Empate | −0.275 | 0.642 |
| Elo: Local | −0.252 | 0.825 |
| Poisson (elegido): Visitante | −0.073 | 0.873 |
| Poisson (elegido): Empate | 0.199 | 0.939 |
| Poisson (elegido): Local | −0.249 | 0.899 |

No se calcularon intervalos para esta tabla. La recta de la frecuencia no se muestra, porque sus probabilidades casi no
cambian entre partidos y el ajuste no es útil. Está en el [informe completo](../reports/test.json).

## Validación

Se evaluaron **36 configuraciones** con 1,900 partidos de 2019-20 a 2023-24. La configuración de cada
familia se eligió antes de cada temporada, con las tres anteriores. La tabla mide ese proceso completo:

| Familia | Log loss | RPS | Brier | Acierto | ECE | Pandemia | Sin pandemia |
|---|---:|---:|---:|---:|---:|---:|---:|
| Frecuencia | 1.0701 | 0.2355 | 0.6478 | 44.1% | 0.029 | 1.0896 | 1.0637 |
| Elo | 0.9833 | 0.2043 | 0.5829 | 53.4% | 0.027 | 1.0283 | 0.9684 |
| Poisson | 0.9736 | 0.2019 | 0.5777 | 53.9% | 0.020 | 0.9997 | 0.9650 |
| Dixon-Coles | 0.9743 | 0.2021 | 0.5782 | 53.6% | 0.021 | 1.0008 | 0.9655 |
| Bayesiano dinámico | 0.9751 | 0.2025 | 0.5787 | 53.9% | 0.021 | 1.0060 | 0.9649 |
| Regresión logística | 0.9763 | 0.2023 | 0.5786 | 54.1% | 0.020 | 1.0099 | 0.9652 |
| Gradient boosting | 0.9787 | 0.2029 | 0.5800 | 53.9% | 0.019 | 1.0169 | 0.9661 |
| Ensamble | 0.9736 | 0.2018 | 0.5773 | 54.1% | 0.016 | 1.0094 | 0.9618 |
| Naive Bayes (solo referencia) | 1.0701 | 0.2156 | 0.6126 | 50.7% | 0.094 | 1.1170 | 1.0546 |

Las dos últimas columnas muestran el log loss.

**Modelo bayesiano:** pudo competir. En las simulaciones previas, la correlación promedio fue de
0.950 (mínimo exigido: 0.8). Los intervalos del 90% incluyeron el 93.5% de los
valores reales; el protocolo aceptaba entre el 80% y el 97%.

Así se compararon las familias, en el orden del protocolo:

| Familia nueva y referencia | Diferencia | Temporadas mejores | Límite superior | Valor p | Decisión |
|---|---:|---:|---:|---:|---:|
| Elo y Frecuencia | −0.0869 | 5 de 5 | −0.05903 | 0.0001 | **Reemplaza** |
| Poisson y Elo | −0.0096 | 4 de 5 | −0.00005 | 0.0044 | **Reemplaza** |
| Dixon-Coles y Poisson | +0.0006 | 1 de 5 | +0.00278 | 0.6848 | No |
| Bayesiano dinámico y Poisson | +0.0015 | 2 de 5 | +0.00546 | 0.5582 | No |
| Regresión logística y Poisson | +0.0026 | 1 de 5 | +0.00864 | 0.9133 | No |
| Gradient boosting y Poisson | +0.0051 | 2 de 5 | +0.01435 | 0.9494 | No |
| Ensamble y Poisson | −0.0000 | 2 de 5 | +0.00535 | 0.4853 | No |

Para reemplazar a la referencia, una familia debía mejorar 0.002 o más, ganar en 4 de 5 temporadas, tener un límite
superior menor que cero y un valor p de 0.05 o menos. El límite tiene en cuenta los 36 intentos.

## Por qué la elección de Poisson es frágil

Poisson reemplazó a Elo por muy poco:

- **Con la semilla del protocolo**, el límite superior fue de
  −0.00005.
- **Con otras 50 semillas**, el límite fue menor que cero solo en 18. Los valores fueron de −0.00055 a +0.00067.
- **Con 200,000 remuestreos**, fue de +0.00015 por fechas y de +0.00016 por semanas. En ambos casos, Poisson **no habría
  reemplazado a Elo**.

Los dos últimos análisis se hicieron después de ver la validación y antes de la prueba. **No cambiaron la elección**,
porque el protocolo fijaba la semilla y los 10,000 remuestreos. La prueba tampoco demostró que Poisson fuera mejor.

La pandemia también influyó. La ventaja de Poisson sobre Elo fue de
0.0096 en total, pero de
0.0033 sin esos partidos. Poisson estima
por separado la localía de ese periodo y Elo no.

## Aporte de las variables

Se compararon las regresiones con un grupo adicional y las que solo usan la base (Elo y goles esperados), con el mismo
valor de C:

| Grupo agregado | C | Diferencia | Intervalo del 95% | Intervalo por semanas |
|---|---:|---:|---:|---:|
| Forma | 0.01 | +0.0000 | −0.0014 a +0.0015 | −0.0014 a +0.0015 |
| Forma | 0.1 | +0.0008 | −0.0011 a +0.0026 | −0.0010 a +0.0026 |
| Localía reciente | 0.01 | −0.0003 | −0.0018 a +0.0012 | −0.0019 a +0.0012 |
| Localía reciente | 0.1 | −0.0000 | −0.0014 a +0.0013 | −0.0014 a +0.0013 |
| Descanso | 0.01 | +0.0005 | −0.0006 a +0.0016 | −0.0007 a +0.0018 |
| Descanso | 0.1 | +0.0009 | −0.0006 a +0.0024 | −0.0007 a +0.0026 |
| Ascensos | 0.01 | +0.0005 | −0.0005 a +0.0016 | −0.0004 a +0.0016 |
| Ascensos | 0.1 | +0.0006 | −0.0005 a +0.0017 | −0.0004 a +0.0017 |
| Cambios de técnico | 0.01 | −0.0001 | −0.0012 a +0.0009 | −0.0012 a +0.0009 |
| Cambios de técnico | 0.1 | −0.0002 | −0.0013 a +0.0009 | −0.0012 a +0.0008 |
| Todos | 0.01 | +0.0012 | −0.0014 a +0.0037 | −0.0016 a +0.0039 |
| Todos | 0.1 | +0.0027 | −0.0003 a +0.0058 | −0.0006 a +0.0060 |

**Ningún grupo demostró mejorar la base.** Todos los intervalos incluyen el cero. Eso no demuestra que los datos no
influyan en el fútbol; solo que no se demostró una mejora aquí. Este análisis no cambió la elección.

Las reglas quitaron los siguientes indicadores porque tenían menos de 200 casos, movían una probabilidad más de 5 puntos
o no variaban:

| Configuración | Indicadores quitados | Temporadas con algún indicador quitado |
|---|---:|---:|
| `logit-promoted-c001` | `away_promoted` | 2013, 2014, 2015, 2016, 2017, 2018, 2019, 2020 |
| `logit-promoted-c01` | `away_promoted` | 2013, 2014, 2015, 2016, 2017, 2018, 2019, 2020 |
| `logit-manager-c001` | `away_new_manager`, `home_new_manager` | 2013, 2014 |
| `logit-manager-c01` | `away_new_manager`, `home_new_manager` | 2013, 2014 |
| `logit-all-c001` | `away_new_manager`, `away_promoted`, `home_new_manager` | 2013, 2014, 2015, 2016, 2017, 2018, 2019, 2020, 2021, 2022, 2023 |
| `logit-all-c01` | `away_new_manager`, `away_promoted`, `home_new_manager` | 2013, 2014, 2015, 2016, 2017, 2018, 2019, 2020, 2021, 2022, 2023 |
| `naive-bayes` | `away_new_manager`, `away_promoted`, `home_new_manager`, `home_promoted` | 2013, 2014, 2015, 2016, 2017, 2018, 2019, 2020, 2021, 2022, 2023 |
| `boost-all-l4` | `away_new_manager`, `away_promoted`, `home_new_manager` | 2013, 2014, 2015, 2016, 2017, 2018, 2019, 2020, 2021, 2022, 2023 |
| `boost-all-l8` | `away_new_manager`, `away_promoted`, `home_new_manager`, `home_promoted` | 2013, 2014, 2015, 2016, 2017, 2018, 2019, 2020, 2021, 2022, 2023 |

Cada fila reúne todas las temporadas. Un indicador puede haberse quitado solo en algunas. El informe no guarda cuál de
las reglas lo quitó.

## Mercados de goles y hándicap

La tabla muestra el log loss **en la prueba**. Todos los mercados de cada modelo salen de una misma matriz de marcadores.
La frecuencia histórica por mercado se calcula por separado, solo con los partidos permitidos:

| Mercado | Poisson (elegido) | Elo | Frecuencia por mercado |
|---|---:|---:|---:|
| Más de 1.5 | 0.5061 | 0.5065 | 0.5109 |
| Más de 2.5 | 0.6865 | 0.6865 | 0.6906 |
| Más de 3.5 | 0.6311 | 0.6327 | 0.6239 |
| Ambos anotan | 0.6863 | 0.6877 | 0.6909 |
| Local −1.5 | 0.4934 | 0.4926 | 0.5296 |
| Local −0.5 | 0.6319 | 0.6298 | 0.6822 |
| Local +0.5 | 0.5827 | 0.5823 | 0.6315 |
| Local +1.5 | 0.3799 | 0.3758 | 0.4180 |
| Marcador exacto | 2.9520 | 2.9498 | 3.0460 |

- Elo no predice goles. Su matriz usa un Dixon-Coles fijo, ajustado a las probabilidades 1X2 de Elo.
- **Más de 3.5:** la frecuencia por mercado fue mejor que Poisson y Elo.
- **No se calcularon intervalos para estas diferencias**, así que no demuestran que un modelo sea mejor en un mercado.
- Los informes también incluyen Brier, ECE y la frecuencia real de los mercados, salvo del marcador exacto.

Sin cuotas históricas, estos resultados **no demuestran que haya apuestas con valor**.

## Todas las configuraciones

Log loss de la validación, en las mismas cinco temporadas. Todas se publican, incluidas las que empeoran. Las columnas de
cada temporada usan las probabilidades calibradas:

| Configuración | Sin calibrar | Calibrada | 2019-20 | 2020-21 | 2021-22 | 2022-23 | 2023-24 |
|---|---:|---:|---:|---:|---:|---:|---:|
| `frequency` | 1.0686 | 1.0701 | 1.067 | 1.098 | 1.074 | 1.054 | 1.059 |
| `elo-k15` | 0.9803 | 0.9833 | 0.986 | 1.049 | 0.963 | 0.982 | 0.936 |
| `elo-k20` | 0.9795 | 0.9822 | 0.984 | 1.050 | 0.964 | 0.977 | 0.936 |
| `elo-k30` | 0.9799 | 0.9822 | 0.982 | 1.052 | 0.967 | 0.972 | 0.938 |
| `poisson-h730` | 0.9753 | 0.9769 | 0.985 | 1.021 | 0.949 | 0.999 | 0.930 |
| `poisson-h365` | 0.9718 | 0.9722 | 0.978 | 1.016 | 0.950 | 0.990 | 0.928 |
| `poisson-h180` | 0.9744 | 0.9730 | 0.979 | 1.014 | 0.958 | 0.978 | 0.937 |
| `dc-h730-s20` | 0.9764 | 0.9774 | 0.987 | 1.022 | 0.950 | 1.000 | 0.929 |
| `dc-h730-s40` | 0.9752 | 0.9771 | 0.985 | 1.023 | 0.948 | 1.000 | 0.930 |
| `dc-h365-s20` | 0.9738 | 0.9724 | 0.979 | 1.015 | 0.950 | 0.991 | 0.926 |
| `dc-h365-s40` | 0.9713 | 0.9724 | 0.977 | 1.017 | 0.949 | 0.990 | 0.928 |
| `dc-h180-s20` | 0.9795 | 0.9739 | 0.982 | 1.013 | 0.960 | 0.979 | 0.936 |
| `dc-h180-s40` | 0.9731 | 0.9733 | 0.978 | 1.015 | 0.957 | 0.978 | 0.938 |
| `bayes-q08` | 0.9718 | 0.9745 | 0.981 | 1.022 | 0.952 | 0.989 | 0.928 |
| `bayes-q15` | 0.9713 | 0.9729 | 0.976 | 1.020 | 0.955 | 0.981 | 0.932 |
| `bayes-q25` | 0.9745 | 0.9751 | 0.976 | 1.023 | 0.960 | 0.978 | 0.939 |
| `logit-base-c001` | 0.9738 | 0.9756 | 0.980 | 1.026 | 0.954 | 0.988 | 0.930 |
| `logit-base-c01` | 0.9742 | 0.9758 | 0.981 | 1.023 | 0.952 | 0.993 | 0.931 |
| `logit-form-c001` | 0.9739 | 0.9757 | 0.981 | 1.026 | 0.954 | 0.986 | 0.931 |
| `logit-form-c01` | 0.9752 | 0.9766 | 0.982 | 1.024 | 0.954 | 0.991 | 0.933 |
| `logit-venue-c001` | 0.9736 | 0.9753 | 0.978 | 1.026 | 0.954 | 0.988 | 0.930 |
| `logit-venue-c01` | 0.9742 | 0.9758 | 0.979 | 1.025 | 0.952 | 0.993 | 0.930 |
| `logit-rest-c001` | 0.9743 | 0.9761 | 0.982 | 1.025 | 0.957 | 0.987 | 0.931 |
| `logit-rest-c01` | 0.9752 | 0.9767 | 0.982 | 1.023 | 0.956 | 0.991 | 0.931 |
| `logit-promoted-c001` | 0.9743 | 0.9761 | 0.982 | 1.025 | 0.955 | 0.988 | 0.931 |
| `logit-promoted-c01` | 0.9749 | 0.9765 | 0.982 | 1.023 | 0.953 | 0.992 | 0.932 |
| `logit-manager-c001` | 0.9736 | 0.9755 | 0.980 | 1.026 | 0.953 | 0.989 | 0.930 |
| `logit-manager-c01` | 0.9741 | 0.9757 | 0.980 | 1.023 | 0.952 | 0.994 | 0.930 |
| `logit-all-c001` | 0.9750 | 0.9768 | 0.982 | 1.025 | 0.957 | 0.988 | 0.932 |
| `logit-all-c01` | 0.9771 | 0.9785 | 0.984 | 1.024 | 0.959 | 0.991 | 0.934 |
| `naive-bayes` | 1.4172 | 1.0701 | 1.067 | 1.136 | 1.048 | 1.101 | 0.999 |
| `boost-base-l4` | 0.9772 | 0.9787 | 0.981 | 1.033 | 0.957 | 0.987 | 0.935 |
| `boost-base-l8` | 0.9822 | 0.9827 | 0.982 | 1.036 | 0.962 | 0.992 | 0.942 |
| `boost-all-l4` | 0.9762 | 0.9775 | 0.975 | 1.032 | 0.963 | 0.985 | 0.932 |
| `boost-all-l8` | 0.9820 | 0.9824 | 0.974 | 1.041 | 0.966 | 0.993 | 0.938 |
| `ensemble` | 0.9717 | 0.9736 | 0.978 | 1.025 | 0.954 | 0.982 | 0.929 |

Ninguna configuración falló, y todas las matrices se ajustaron correctamente. La configuración final no quedó en un
límite de la búsqueda. **Naive Bayes** se incluyó solo como referencia y no podía elegirse. Antes de calibrar, tuvo
el peor log loss. Supone que las variables son independientes entre sí, aunque muchas se calculan con los mismos
resultados. Esto puede hacer que se confíe demasiado, aunque **no se probó que sea la única causa**.

## Limitaciones

- **La prueba ya se usó.** No sirve para elegir o mejorar otra versión.
- **La elección de Poisson fue frágil**, y la prueba no confirmó su ventaja sobre Elo.
- **Son pocas temporadas.** Los equipos, los técnicos y la competencia pueden cambiar.
- **No hay datos históricos permitidos** de cuotas, tiros, xG, árbitro, lesiones ni alineaciones. Tampoco se evaluaron los
  viajes ni el descanso con otras competiciones.
- **Las fuentes muestran su versión actual.** D−2 reduce el riesgo de usar información futura, pero no demuestra qué se
  publicó antes de cada partido.
- **Durante la auditoría se vieron algunos marcadores del periodo de prueba.** No se usaron para elegir modelos ni
  umbrales.

## Cómo reproducir los resultados

Necesitas los mismos originales, código y dependencias. El repositorio no incluye los datos, y las fuentes pueden
cambiar. Si la versión de los datos no es `adf2d3041010c810`, el programa se detiene.

```powershell
.\run.ps1 validate --workers 3   # Se puede repetir: solo usa datos de desarrollo
.\.venv\Scripts\python scripts\make_model_docs.py --check
```

`validate` reemplaza `reports/validation.json` y debe dar la huella de resultados
`914b5f7d4df50362`. Antes de la prueba, se ejecutó con 10 y 3 procesos y dio resultados idénticos.
Después se agregó la referencia de frecuencia; todo lo demás no cambió.

**La prueba no se puede repetir.** Estos archivos permiten comprobar qué se ejecutó:
[configuración fijada](../config/frozen.json), [registro de uso](../reports/test_usage.json) y
[resultado](../reports/test.json). La huella del resultado es `70da8cdbed5b9399`. Los informes solo contienen
totales, no los resultados de cada partido.
