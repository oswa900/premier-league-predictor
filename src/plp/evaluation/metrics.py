"""Métricas, calibración e intervalos por bloques de fechas."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

import numpy as np
from numpy.typing import NDArray
from scipy.optimize import minimize, minimize_scalar

Array = NDArray[np.float64]
Labels = NDArray[np.int64]


def check_probabilities(p: Array) -> None:
    if p.ndim != 2 or not np.all(np.isfinite(p)) or np.any(p <= 0) or not np.allclose(p.sum(axis=1), 1, atol=1e-9):
        raise ValueError("Las probabilidades deben ser positivas y sumar 1")


def log_losses(p: Array, y: Labels) -> Array:
    """Log loss de cada partido."""
    check_probabilities(p)
    return -np.log(p[np.arange(len(y)), y])


def brier_scores(p: Array, y: Labels) -> Array:
    check_probabilities(p)
    return ((p - np.eye(p.shape[1])[y]) ** 2).sum(axis=1)


def rps_scores(p: Array, y: Labels) -> Array:
    """RPS: tiene en cuenta el orden local, empate y visitante."""
    check_probabilities(p)
    difference = np.cumsum(p - np.eye(p.shape[1])[y], axis=1)[:, :-1]
    return (difference**2).sum(axis=1) / (p.shape[1] - 1)


def accuracy(p: Array, y: Labels) -> float:
    return float(np.mean(p.argmax(axis=1) == y))


def ece(p: Array, y: Labels, bins: int = 10) -> float:
    """Error de calibración promedio de todos los resultados, con grupos del mismo ancho."""
    check_probabilities(p)
    errors = []
    for k in range(p.shape[1]):
        group = np.minimum((p[:, k] * bins).astype(int), bins - 1)
        hit = (y == k).astype(float)
        total = np.bincount(group, weights=p[:, k] - hit, minlength=bins)
        errors.append(np.abs(total).sum() / len(y))
    return float(np.mean(errors))


def calibration_line(p: Array, y: Labels) -> list[dict[str, float | None]]:
    """Intercepto y pendiente de cada resultado. Los valores ideales son 0 y 1."""
    check_probabilities(p)
    out: list[dict[str, float | None]] = []
    for k in range(p.shape[1]):
        x = np.log(p[:, k]) - np.log1p(-p[:, k])
        hit = (y == k).astype(float)
        if hit.min() == hit.max() or np.ptp(x) < 1e-12:
            # Sin ambos resultados o sin variación, la recta no está definida.
            out.append({"intercept": None, "slope": None})
            continue

        def loss(b: Array) -> tuple[float, Array]:
            z = b[0] + b[1] * x
            q = 1 / (1 + np.exp(-z))
            value = np.logaddexp(0, z).mean() - (hit * z).mean()
            return float(value), np.array([(q - hit).mean(), ((q - hit) * x).mean()])

        r = minimize(loss, np.array([0.0, 1.0]), jac=True, method="BFGS", options={"gtol": 1e-7})
        out.append({"intercept": float(r.x[0]), "slope": float(r.x[1])})
    return out


def apply_temperature(p: Array, temperature: float) -> Array:
    """Una temperatura mayor que 1 hace menos extremas las probabilidades."""
    z = np.log(p) / temperature
    z -= z.max(axis=1, keepdims=True)
    q = np.exp(z)
    return q / q.sum(axis=1, keepdims=True)


def fit_temperature(p: Array, y: Labels, limits: tuple[float, float]) -> float:
    check_probabilities(p)
    r = minimize_scalar(
        lambda t: float(log_losses(apply_temperature(p, t), y).mean()),
        bounds=limits, method="bounded", options={"xatol": 1e-6},
    )
    if not r.success:
        raise RuntimeError("No se pudo ajustar la temperatura")
    return float(r.x)


# Intervalos

@dataclass(frozen=True)
class Blocks:
    """Suma de las diferencias y cantidad de partidos de cada bloque."""

    sums: Array
    counts: Array


def group_blocks(values: Array, blocks: Sequence[object]) -> Blocks:
    """`values` puede tener varias columnas. Cada bloque agrupa todos los partidos de una fecha o semana."""
    v = values.reshape(len(values), -1)
    if len(v) != len(blocks) or len(v) == 0:
        raise ValueError("Cada valor necesita un bloque")
    names = {b: i for i, b in enumerate(sorted(set(blocks)))}  # type: ignore[type-var]
    index = np.array([names[b] for b in blocks])
    sums = np.zeros((len(names), v.shape[1]))
    np.add.at(sums, index, v)
    return Blocks(sums, np.bincount(index, minlength=len(names)).astype(float))


def bootstrap_means(values: Array, blocks: Sequence[object], samples: int, seed: int) -> Array:
    """Medias de `samples` remuestreos de bloques completos, con una columna por cada columna de `values`."""
    b = group_blocks(values, blocks)
    n = len(b.counts)
    rng = np.random.default_rng(seed)
    out = np.empty((samples, b.sums.shape[1]))
    # Se calcula en partes, para no usar demasiada memoria.
    for start in range(0, samples, 500):
        size = min(500, samples - start)
        weights = rng.multinomial(n, np.full(n, 1 / n), size=size).astype(float)
        out[start:start + size] = (weights @ b.sums) / (weights @ b.counts)[:, None]
    return out


def interval(values: Array, blocks: Sequence[object], samples: int, seed: int, level: float = 0.95) -> list[float]:
    means = bootstrap_means(values, blocks, samples, seed)[:, 0]
    tail = (1 - level) / 2
    return [float(np.quantile(means, tail)), float(np.quantile(means, 1 - tail))]


def upper_bound(values: Array, blocks: Sequence[object], samples: int, seed: int, alpha: float) -> float:
    """Límite superior unilateral de la media."""
    return float(np.quantile(bootstrap_means(values, blocks, samples, seed)[:, 0], 1 - alpha))


def block_standard_error(values: Array, blocks: Sequence[object]) -> float:
    """Error estándar de la media, con los partidos agrupados por bloque."""
    b = group_blocks(values, blocks)
    n = len(b.counts)
    if n < 2:
        raise ValueError("Se necesitan al menos dos bloques")
    residual = b.sums[:, 0] - values.mean() * b.counts
    return float(np.sqrt(n / (n - 1) * (residual**2).sum()) / b.counts.sum())


def reality_check(differences: Array, blocks: Sequence[object], samples: int, seed: int) -> float:
    """Reality Check de White.

    Cada columna es la pérdida de una configuración menos la de la referencia. Un valor negativo es una mejora.
    """
    d = differences.reshape(len(differences), -1)
    n = len(d)
    mean = d.mean(axis=0)
    observed = np.sqrt(n) * np.max(-mean)
    means = bootstrap_means(d, blocks, samples, seed)
    simulated = np.sqrt(n) * np.max(-(means - mean), axis=1)
    return float((1 + np.count_nonzero(simulated >= observed)) / (samples + 1))
