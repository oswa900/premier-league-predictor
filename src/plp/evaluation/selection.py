"""Reglas de selección del protocolo. Solo usan la pérdida de cada partido, así que se pueden probar por separado."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence

import numpy as np
from numpy.typing import NDArray

from plp.evaluation.metrics import block_standard_error, reality_check, upper_bound

Array = NDArray[np.float64]


@dataclass(frozen=True)
class Losses:
    """Log loss 1X2 de cada configuración en los mismos partidos."""

    values: dict[str, Array]
    season: NDArray[np.int64]
    day: NDArray[np.int64]


def choose_in_family(losses: Losses, ids: Sequence[str], seasons: Sequence[int]) -> str:
    """Elige la primera configuración que está a un error estándar o menos de la mejor."""
    rows = np.isin(losses.season, seasons)
    blocks = list(losses.day[rows])
    if not rows.any() or set(losses.season[rows]) != set(seasons):
        raise ValueError("Faltan temporadas para la selección")
    means = {i: float(losses.values[i][rows].mean()) for i in ids}
    best = min(ids, key=lambda i: means[i])
    for i in ids:
        if i == best:
            return i
        difference = losses.values[i][rows] - losses.values[best][rows]
        if means[i] - means[best] <= block_standard_error(difference, blocks):
            return i
    raise AssertionError("inalcanzable")


def nested(
    losses: Losses, ids: Sequence[str], outer: Sequence[int], inner: int
) -> tuple[dict[int, str], Array]:
    """Para cada temporada externa, elige con las anteriores. Devuelve las elecciones y las pérdidas externas."""
    choices: dict[int, str] = {}
    out = np.full(len(losses.season), np.nan)
    for season in outer:
        choice = choose_in_family(losses, ids, range(season - inner, season))
        choices[season] = choice
        rows = losses.season == season
        out[rows] = losses.values[choice][rows]
    rows = np.isin(losses.season, outer)
    return choices, out[rows]


def compare_families(
    protocol: Any, losses: Losses, families: dict[str, list[str]]
) -> tuple[str, list[dict[str, Any]], dict[str, dict[int, str]], dict[str, Array]]:
    """Compara las familias en el orden del protocolo.

    `families` solo contiene las que pueden competir. Devuelve la elegida, cada comparación, las configuraciones elegidas
    y las pérdidas externas de cada familia.
    """
    e, s = protocol["evaluation"], protocol["selection"]
    outer, samples = e["outer_seasons"], e["bootstrap_samples"]
    rows = np.isin(losses.season, outer)
    season, blocks = losses.season[rows], list(losses.day[rows])
    if set(season) != set(outer):
        raise ValueError("Faltan temporadas externas")
    # El número de intentos incluye todas las configuraciones, aunque alguna haya fallado.
    alpha = s["alpha"] / len(protocol.configurations)

    choices: dict[str, dict[int, str]] = {}
    results: dict[str, Array] = {}
    for name in s["family_order"]:
        if name in families:
            choices[name], results[name] = nested(losses, families[name], outer, e["inner_seasons"])

    incumbent = s["family_order"][0]
    steps: list[dict[str, Any]] = []
    for name in s["family_order"][1:]:
        if name not in families:
            continue
        reference = results[incumbent]
        difference = results[name] - reference
        by_season = {int(y): float(difference[season == y].mean()) for y in outer}
        mean = float(difference.mean())
        bound = upper_bound(difference, blocks, samples, protocol.seed, alpha)
        # Todas las configuraciones de la familia se comparan con las pérdidas de la referencia actual.
        every = np.stack([losses.values[i][rows] - reference for i in families[name]], axis=1)
        p = reality_check(every, blocks, samples, protocol.seed)
        checks = {
            "improvement": mean <= -s["min_improvement"],
            "seasons": sum(v < 0 for v in by_season.values()) >= s["min_seasons_better"],
            "upper_bound": bound < 0,
            "reality_check": p <= s["alpha"],
        }
        accepted = all(checks.values())
        steps.append({
            "challenger": name, "incumbent": incumbent, "difference": mean, "by_season": by_season,
            "seasons_better": sum(v < 0 for v in by_season.values()), "upper_bound": bound, "alpha": alpha,
            "reality_check_p": p, "checks": checks, "accepted": accepted,
        })
        if accepted:
            incumbent = name
    return incumbent, steps, choices, results
