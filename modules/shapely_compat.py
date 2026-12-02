"""Shapely compatibility helpers.

The codebase was originally developed using Shapely 2.x, where a number of
helpers are available at the package top-level (e.g. ``shapely.get_parts`` and
``shapely.get_coordinates``). Many production images (and this repository's
current dependency set) still use Shapely 1.7.x where those helpers are not
present.

This module provides a small, stable surface that works with both Shapely 1.7
and Shapely 2.x.
"""

from __future__ import annotations

from typing import List

import numpy as np

from shapely.geometry import (  # type: ignore
    LinearRing,
    LineString,
    MultiLineString,
    MultiPolygon,
    Point,
    Polygon,
)


def get_parts(geom) -> List:
    """Return a list of component geometries.

    - For single geometries, returns ``[geom]``.
    - For multi-geometries and geometry collections, returns ``list(geom.geoms)``.
    """

    if geom is None:
        return []
    geoms = getattr(geom, "geoms", None)
    if geoms is None:
        return [geom]
    return list(geoms)


def get_num_geometries(geom) -> int:
    """Return the number of component geometries."""

    return len(get_parts(geom))


def get_coordinates(geom, include_z: bool = False) -> np.ndarray:
    """Return geometry coordinates as an ``Nx2`` (or ``Nx3``) NumPy array.

    This helper covers the limited set of geometries used in this project
    (Point, LineString/LinearRing, Polygon and their multi variants).

    For multi-geometries, coordinates are concatenated and separated by a row of
    NaNs so that callers can detect boundaries when required.
    """

    if geom is None:
        return np.zeros((0, 3 if include_z else 2), dtype=float)

    parts = get_parts(geom)
    rows = []
    dims = 3 if include_z else 2

    for i, part in enumerate(parts):
        if isinstance(part, Point):
            if include_z:
                z = part.z if hasattr(part, "z") else 0.0
                rows.append([part.x, part.y, z])
            else:
                rows.append([part.x, part.y])
        else:
            if isinstance(part, Polygon):
                coord_seq = part.exterior.coords
            else:
                coord_seq = getattr(part, "coords", None)
                if coord_seq is None and hasattr(part, "exterior"):
                    coord_seq = part.exterior.coords

            if coord_seq is not None:
                for c in coord_seq:
                    if include_z:
                        if len(c) >= 3:
                            rows.append([c[0], c[1], c[2]])
                        else:
                            rows.append([c[0], c[1], 0.0])
                    else:
                        rows.append([c[0], c[1]])

        # separator between parts
        if i != len(parts) - 1:
            rows.append([np.nan] * dims)

    return np.asarray(rows, dtype=float)


def simplify(geom, tolerance: float, preserve_topology: bool = True):
    """Simplify a geometry (method-backed in Shapely 1.7 and 2.x)."""

    if geom is None:
        return None
    return geom.simplify(tolerance, preserve_topology=preserve_topology)


def area(geom) -> float:
    """Return the scalar area of a geometry."""

    return float(getattr(geom, "area", 0.0))


def equals(a, b) -> bool:
    """Compatibility wrapper for geometry equality."""

    if a is None or b is None:
        return False
    return bool(a.equals(b))
