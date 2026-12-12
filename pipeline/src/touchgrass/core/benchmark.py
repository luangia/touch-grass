"""Comparing TouchGrass with an external park-access model (Stage 12, D-027).

Pure functions, no I/O:

``weighted_share``      population share of a yes/no mask
``points_within``       which points fall inside a set of polygons (ParkServe service areas)
``decompose``           split a gap between two models into named steps, every order of the
                        swappable knobs, plus each knob's average (Shapley) effect
``agreement``           resident-weighted 2x2 agreement between two yes/no answers, with
                        Cohen's kappa

Decomposition, in short: with knobs K and the share measured for every subset S of K
(``share[S]`` = ours with the knobs in S switched to theirs), one order of switching
gives steps share[S+k] - share[S] that telescope to share[K] - share[{}]. Different orders
give different step sizes when knobs interact; the Shapley value averages a knob's step
over all |K|! orders, so the averages still add up to the same total.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Iterable, Mapping
from typing import Any

import geopandas as gpd
import numpy as np


def weighted_share(pop: np.ndarray, mask: np.ndarray) -> float:
    total = float(pop.sum())
    return float(pop[mask].sum()) / total if total else 0.0


def points_within(points: gpd.GeoSeries, polygons: gpd.GeoSeries) -> np.ndarray:
    """True for each point inside (or on the edge of) any polygon; same CRS required."""
    if points.crs != polygons.crs:
        raise ValueError(f"CRS mismatch: points {points.crs} vs polygons {polygons.crs}")
    hit = np.zeros(len(points), dtype=bool)
    if len(points) == 0 or len(polygons) == 0:
        return hit
    tree = polygons.sindex
    idx_pt, _ = tree.query(points.values, predicate="intersects")
    hit[np.unique(idx_pt)] = True
    return hit


Knob = str


def decompose(knobs: list[Knob], share: Mapping[frozenset[Knob], float]) -> dict[str, Any]:
    """Every order of switching ``knobs``, and each knob's Shapley value.

    ``share`` must hold a value for every subset of ``knobs`` (2^n entries).
    """
    all_k = frozenset(knobs)
    missing = [s for s in subsets(knobs) if s not in share]
    if missing:
        raise ValueError(f"share is missing {len(missing)} subset(s), e.g. {sorted(missing[0])}")
    orders: list[dict[str, Any]] = []
    deltas: dict[Knob, list[float]] = {k: [] for k in knobs}
    for perm in itertools.permutations(knobs):
        state: frozenset[Knob] = frozenset()
        steps = []
        for k in perm:
            nxt = state | {k}
            delta = share[nxt] - share[state]
            steps.append({"knob": k, "delta": delta})
            deltas[k].append(delta)
            state = nxt
        orders.append({"order": list(perm), "steps": steps})
    shapley = {k: sum(v) / math.factorial(len(knobs)) for k, v in deltas.items()}
    spread = {k: {"min": min(v), "max": max(v)} for k, v in deltas.items()}
    return {
        "start": share[frozenset()],
        "end": share[all_k],
        "total": share[all_k] - share[frozenset()],
        "shapley": shapley,
        "spread": spread,
        "orders": orders,
    }


def subsets(knobs: Iterable[Knob]) -> list[frozenset[Knob]]:
    """Every subset of ``knobs``, smallest first (the runs ``decompose`` needs)."""
    ks = list(knobs)
    return [frozenset(c) for r in range(len(ks) + 1) for c in itertools.combinations(ks, r)]


def agreement(pop: np.ndarray, ours: np.ndarray, theirs: np.ndarray) -> dict[str, Any]:
    """Resident-weighted agreement between two yes/no answers per block.

    Cohen's kappa = (p_o - p_e) / (1 - p_e): observed agreement p_o corrected for the
    agreement p_e expected if the two answers were independent with the same marginals.
    """
    pop = np.asarray(pop, dtype=float)
    ours = np.asarray(ours, dtype=bool)
    theirs = np.asarray(theirs, dtype=bool)
    total = pop.sum()
    cells = {
        "both": float(pop[ours & theirs].sum()),
        "ours_only": float(pop[ours & ~theirs].sum()),
        "theirs_only": float(pop[~ours & theirs].sum()),
        "neither": float(pop[~ours & ~theirs].sum()),
    }
    if total == 0:
        return {"population": cells, "agreement": None, "kappa": None}
    p_o = (cells["both"] + cells["neither"]) / total
    p_ours = (cells["both"] + cells["ours_only"]) / total
    p_theirs = (cells["both"] + cells["theirs_only"]) / total
    p_e = p_ours * p_theirs + (1 - p_ours) * (1 - p_theirs)
    kappa = (p_o - p_e) / (1 - p_e) if p_e < 1 else 1.0
    blocks = {
        "both": int((ours & theirs).sum()),
        "ours_only": int((ours & ~theirs).sum()),
        "theirs_only": int((~ours & theirs).sum()),
        "neither": int((~ours & ~theirs).sum()),
    }
    return {"population": cells, "blocks": blocks, "agreement": p_o, "kappa": kappa}
