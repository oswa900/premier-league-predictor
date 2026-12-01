"""Clasificadores 1X2: regresión logística, Naive Bayes y boosting. Se entrenan antes de cada temporada."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Sequence

import numpy as np
from numpy.typing import NDArray
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.naive_bayes import GaussianNB

Array = NDArray[np.float64]
Labels = NDArray[np.int64]
Factory = Callable[[], Any]

# Evita una probabilidad de 0, sobre todo con Naive Bayes. No cambia las demás de forma apreciable.
FLOOR = 1e-9


@dataclass(frozen=True)
class Trained:
    model: Any
    columns: tuple[int, ...]
    mean: Array
    scale: Array
    removed: tuple[str, ...]

    def predict(self, x: Array) -> Array:
        columns = list(self.columns)
        p = self.model.predict_proba((x[:, columns] - self.mean) / self.scale)
        p = np.maximum(p, FLOOR)
        return p / p.sum(axis=1, keepdims=True)


def make_factory(protocol: Any, configuration: dict[str, Any]) -> Factory:
    family = configuration["family"]
    if family in ("logistic", "elo"):
        c = configuration["c"] if family == "logistic" else protocol["elo"]["logistic_c"]
        return lambda: LogisticRegression(C=c, solver="lbfgs", tol=1e-8, max_iter=5000)
    if family == "naive_bayes":
        return GaussianNB
    if family == "boosting":
        b = protocol["boosting"]
        return lambda: HistGradientBoostingClassifier(
            learning_rate=b["learning_rate"], max_iter=b["iterations"], max_leaf_nodes=configuration["leaves"],
            min_samples_leaf=b["min_samples_leaf"], l2_regularization=b["l2"], early_stopping=False,
            random_state=protocol.seed,
        )
    raise ValueError(f"La familia {family} no es un clasificador")


def train(
    factory: Factory, x: Array, y: Labels, names: Sequence[str], special: Sequence[str], *,
    min_cases: int, max_effect: float,
) -> Trained:
    """Entrena y aplica las reglas de las categorías especiales. Solo usa los datos de entrenamiento.

    El efecto de cada indicador se comprueba sin mirar los resultados.
    """
    if set(np.unique(y)) != {0, 1, 2}:
        raise ValueError("El entrenamiento necesita los tres resultados")
    # Reglas previas: las variables sin variación y los indicadores con pocos casos no se usan.
    active = [
        i for i, name in enumerate(names)
        if np.ptp(x[:, i]) > 0 and (name not in special or int((x[:, i] == 1).sum()) >= min_cases)
    ]
    removed = [n for i, n in enumerate(names) if i not in active]
    while True:
        if not active:
            raise ValueError("No quedan variables para entrenar")
        data = x[:, active]
        mean, scale = data.mean(axis=0), data.std(axis=0)
        model = factory()
        model.fit((data - mean) / scale, y)
        if list(model.classes_) != [0, 1, 2]:
            raise ValueError("El orden de los resultados no es el esperado")
        trained = Trained(model, tuple(active), mean, scale, tuple(removed))
        too_strong = []
        for i in active:
            if names[i] not in special:
                continue
            on, off = x.copy(), x.copy()
            on[:, i], off[:, i] = 1.0, 0.0
            if np.abs(trained.predict(on) - trained.predict(off)).max() > max_effect:
                too_strong.append(i)
        if not too_strong:
            return trained
        active = [i for i in active if i not in too_strong]
        removed += [names[i] for i in too_strong]
