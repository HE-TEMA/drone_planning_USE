#!/usr/bin/env python3
"""
Generate TEMA-style drone-planning intermediates + trajectories from one or more OGMs (GeoTIFF).

Key properties:
- Input GeoTIFF CRS: EPSG:4326 (WGS84 lon/lat)
- Internal planning CRS: EPSG:3035 (meters)
- Resample grid at a fixed resolution (default 5 m)
- NO downsampling of sigma/entropy (as requested)
- Saves all intermediate arrays (NPY), rasters (GeoTIFF), polygons (GeoJSON), and routes (GeoJSON+CSV)
"""

from __future__ import annotations

import argparse
import heapq
import json
import math
import os
from dataclasses import asdict, dataclass
from typing import Dict, List, Optional, Tuple

import numpy as np
import rasterio
from rasterio.transform import from_origin
from rasterio.warp import Resampling, reproject
from rasterio.features import shapes as raster_shapes

from pyproj import Transformer
from shapely.geometry import shape, mapping, Polygon, MultiPolygon, LineString
from shapely.ops import unary_union
from shapely import affinity

import matplotlib.pyplot as plt

from rasterio.transform import from_origin, array_bounds
from rasterio.warp import Resampling, reproject, calculate_default_transform



DST_CRS = "EPSG:3035"
SRC_CRS = "EPSG:4326"


@dataclass
class RunParams:
    res_m: float
    p_floor: float
    hazard_mode: str
    hazard_name: str
    hazard_prob_thr: float
    hazard_buffer_m: float
    survey_prob_min: Optional[float]
    survey_prob_max: Optional[float]
    smooth_sigma_m: float
    sigma_floor_frac: float
    sigma_quantile: Optional[float]
    min_cells: int
    sweep_m: float
    sample_step_m: float
    max_route_m: float
    forced_uav_count: Optional[int]
    route_simplify_m: float
    base_lon: Optional[float]
    base_lat: Optional[float]
    keep_largest_polygon: bool
    add_base_to_route: bool


def ensure_dir(p: str) -> None:
    os.makedirs(p, exist_ok=True)


def read_src_array(src_path: str) -> Tuple[np.ndarray, rasterio.Affine, str, Tuple[float, float, float, float]]:
    with rasterio.open(src_path) as ds:
        if ds.count != 1:
            raise ValueError(f"Expected single-band GeoTIFF, got {ds.count} bands: {src_path}")
        if ds.crs is None:
            raise ValueError(f"Input has no CRS: {src_path}")
        if str(ds.crs).upper().endswith("4326") is False and str(ds.crs) != SRC_CRS:
            raise ValueError(f"Expected {SRC_CRS}, got {ds.crs}: {src_path}")

        arr = ds.read(1).astype(np.float32)
        arr = np.nan_to_num(arr, nan=0.0, posinf=0.0, neginf=0.0)
        arr = np.clip(arr, 0.0, 1.0)
        return arr, ds.transform, str(ds.crs), (ds.bounds.left, ds.bounds.bottom, ds.bounds.right, ds.bounds.top)


def build_dst_grid(bounds_ll: Tuple[float, float, float, float], res_m: float) -> Tuple[rasterio.Affine, int, int, Tuple[float, float, float, float]]:
    left, bottom, right, top = bounds_ll
    tr = Transformer.from_crs(SRC_CRS, DST_CRS, always_xy=True)

    xs, ys = tr.transform([left, left, right, right], [bottom, top, bottom, top])
    minx, maxx = float(min(xs)), float(max(xs))
    miny, maxy = float(min(ys)), float(max(ys))

    width = int(math.ceil((maxx - minx) / res_m))
    height = int(math.ceil((maxy - miny) / res_m))

    maxx_aligned = minx + width * res_m
    miny_aligned = maxy - height * res_m

    dst_transform = from_origin(minx, maxy, res_m, res_m)
    dst_bounds = (minx, miny_aligned, maxx_aligned, maxy)
    return dst_transform, width, height, dst_bounds


def reproject_to_3035(src_arr: np.ndarray, src_transform: rasterio.Affine, res_m: float,
                      bounds_ll: Tuple[float, float, float, float]) -> Tuple[np.ndarray, rasterio.Affine, Tuple[float, float, float, float]]:
    dst_transform, dst_w, dst_h, dst_bounds = build_dst_grid(bounds_ll, res_m)
    dst = np.zeros((dst_h, dst_w), dtype=np.float32)

    reproject(
        source=src_arr,
        destination=dst,
        src_transform=src_transform,
        src_crs=SRC_CRS,
        dst_transform=dst_transform,
        dst_crs=DST_CRS,
        resampling=Resampling.bilinear,
        num_threads=2,
    )
    dst = np.nan_to_num(dst, nan=0.0, posinf=0.0, neginf=0.0)
    dst = np.clip(dst, 0.0, 1.0)
    return dst, dst_transform, dst_bounds


def gaussian_smooth(arr: np.ndarray, sigma_m: float, res_m: float) -> np.ndarray:
    if sigma_m <= 0:
        return arr.copy()
    try:
        from scipy.ndimage import gaussian_filter
    except Exception as e:
        raise ImportError("scipy is required for smoothing: pip install scipy") from e

    sigma_px = float(sigma_m / res_m)
    return gaussian_filter(arr, sigma=sigma_px).astype(np.float32)


def bernoulli_entropy(p: np.ndarray, eps: float = 1e-6) -> np.ndarray:
    p2 = np.clip(p, eps, 1.0 - eps)
    return (-p2 * np.log(p2) - (1.0 - p2) * np.log(1.0 - p2)).astype(np.float32)


def build_planning_masks(raw3035: np.ndarray,
                         sigma: np.ndarray,
                         sigma_thr: float,
                         hazard_mode: str,
                         hazard_prob_thr: float,
                         res_m: float,
                         hazard_buffer_m: float = 0.0,
                         survey_prob_min: Optional[float] = None,
                         survey_prob_max: Optional[float] = None) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    uncertainty_mask = sigma >= sigma_thr
    hazard_mask = raw3035 >= hazard_prob_thr
    if hazard_buffer_m > 0 and np.any(hazard_mask):
        try:
            from scipy.ndimage import distance_transform_edt
        except Exception as e:
            raise ImportError("scipy is required for hazard buffering: pip install scipy") from e
        distance_to_hazard_m = distance_transform_edt(~hazard_mask) * float(res_m)
        hazard_mask = hazard_mask | (distance_to_hazard_m <= float(hazard_buffer_m))
    survey_mask = uncertainty_mask

    if survey_prob_min is not None:
        survey_mask = survey_mask & (raw3035 >= float(survey_prob_min))
    if survey_prob_max is not None:
        survey_mask = survey_mask & (raw3035 < float(survey_prob_max))

    if hazard_mode == "avoid":
        survey_mask = survey_mask & (~hazard_mask)
        traversal_mask = ~hazard_mask
    elif hazard_mode == "none":
        survey_mask = survey_mask.copy()
        traversal_mask = np.ones_like(uncertainty_mask, dtype=bool)
        hazard_mask = np.zeros_like(uncertainty_mask, dtype=bool)
    else:
        raise ValueError(f"Unsupported hazard mode: {hazard_mode}")

    return uncertainty_mask, hazard_mask, survey_mask & traversal_mask


def write_geotiff(path: str, arr: np.ndarray, transform: rasterio.Affine, crs: str, nodata: float = 0.0) -> None:
    ensure_dir(os.path.dirname(path))
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=arr.shape[0],
        width=arr.shape[1],
        count=1,
        dtype="float32",
        crs=crs,
        transform=transform,
        nodata=nodata,
        compress="deflate",
    ) as ds:
        ds.write(arr.astype(np.float32), 1)


def plot_raster(path: str, arr: np.ndarray, transform: rasterio.Affine, title: str,
                xlabel: str = "", ylabel: str = "",
                overlay_lines: Optional[List[LineString]] = None,
                overlay_polys: Optional[List[Polygon]] = None,
                dpi: int = 100,
                pad_inches: float = 0.0) -> None:

    ensure_dir(os.path.dirname(path))

    x0 = transform.c
    y0 = transform.f
    resx = transform.a
    resy = -transform.e
    h, w = arr.shape
    extent = (x0, x0 + w * resx, y0 - h * resy, y0)

    fig, ax = plt.subplots(figsize=(10, 6))
    im = ax.imshow(arr, extent=extent, origin="upper")

    # compact colorbar (still compatible with tight bbox)
    fig.colorbar(im, ax=ax, fraction=0.046, pad=0.02)

    ax.set_title(title)
    if xlabel:
        ax.set_xlabel(xlabel)
    if ylabel:
        ax.set_ylabel(ylabel)

    # remove internal margins around the raster
    ax.margins(x=0, y=0)

    if overlay_polys:
        for poly in overlay_polys:
            if poly.is_empty:
                continue
            xs, ys = poly.exterior.xy
            ax.plot(xs, ys, linewidth=1.0)
            for hole in poly.interiors:
                hx, hy = hole.xy
                ax.plot(hx, hy, linewidth=0.8)

    if overlay_lines:
        for ls in overlay_lines:
            if ls.is_empty:
                continue
            xs, ys = ls.xy
            ax.plot(xs, ys, linewidth=1.5)

    # tight export (minimal whitespace)
    fig.savefig(path, dpi=dpi, bbox_inches="tight", pad_inches=pad_inches)
    plt.close(fig)


def mask_to_polygons(mask: np.ndarray, transform: rasterio.Affine, res_m: float, min_cells: int) -> List[Polygon]:
    min_area = float(min_cells) * (res_m ** 2)

    geom_list: List[Polygon] = []
    for geom, val in raster_shapes(mask.astype(np.uint8), mask=mask, transform=transform):
        if val != 1:
            continue
        g = shape(geom)
        if g.is_empty:
            continue
        if isinstance(g, Polygon):
            polys = [g]
        elif isinstance(g, MultiPolygon):
            polys = list(g.geoms)
        else:
            continue

        for p in polys:
            if p.area >= min_area:
                geom_list.append(p)

    return geom_list


def pick_planning_polygons(polys: List[Polygon], keep_largest: bool) -> List[Polygon]:
    if not polys:
        return []
    merged = unary_union(polys)
    if isinstance(merged, Polygon):
        return [merged]
    if isinstance(merged, MultiPolygon):
        if keep_largest:
            return [max(list(merged.geoms), key=lambda g: g.area)]
        return sorted(list(merged.geoms), key=lambda g: g.area, reverse=True)
    hull = unary_union(polys).convex_hull
    return [hull] if isinstance(hull, Polygon) and not hull.is_empty else []


def min_rect_angle(poly: Polygon) -> float:
    rect = poly.minimum_rotated_rectangle
    coords = list(rect.exterior.coords)
    if len(coords) < 4:
        return 0.0
    edges = []
    for i in range(4):
        x1, y1 = coords[i]
        x2, y2 = coords[(i + 1) % 4]
        dx, dy = x2 - x1, y2 - y1
        edges.append((dx, dy, math.hypot(dx, dy)))
    dx, dy, _ = max(edges, key=lambda e: e[2])
    return math.degrees(math.atan2(dy, dx))


def sample_linestring(ls: LineString, step_m: float) -> List[Tuple[float, float]]:
    if step_m <= 0:
        return list(ls.coords)
    pts: List[Tuple[float, float]] = []
    length = float(ls.length)
    if length == 0:
        return list(ls.coords)
    n = max(1, int(math.ceil(length / step_m)))
    for i in range(n + 1):
        d = min(length, i * step_m)
        p = ls.interpolate(d)
        pts.append((float(p.x), float(p.y)))
    return pts


def lawnmower_segments(poly: Polygon, sweep_m: float, sample_step_m: float) -> List[List[Tuple[float, float]]]:
    if poly.is_empty:
        return []

    angle = min_rect_angle(poly)
    center = poly.centroid
    poly_r = affinity.rotate(poly, -angle, origin=(center.x, center.y), use_radians=False)

    minx, miny, maxx, maxy = poly_r.bounds
    margin = max(5.0, 0.5 * sweep_m)
    half_sweep = 0.5 * sweep_m
    y_values: List[float] = []
    if maxy - miny <= sweep_m:
        y_values.append(0.5 * (miny + maxy))
    else:
        y = miny + half_sweep
        while y <= maxy:
            y_values.append(y)
            y += sweep_m
        upper_center = maxy - half_sweep
        if y_values and upper_center - y_values[-1] > 1e-6:
            y_values.append(upper_center)
    if not y_values:
        y_values.append(0.5 * (miny + maxy))

    min_center_spacing = max(1e-6, 0.5 * sweep_m)
    spaced_y_values: List[float] = []
    for y in y_values:
        if spaced_y_values and y - spaced_y_values[-1] < min_center_spacing:
            spaced_y_values[-1] = 0.5 * (spaced_y_values[-1] + y)
        else:
            spaced_y_values.append(y)
    y_values = spaced_y_values

    stripes: List[Tuple[LineString, bool]] = []

    for stripe_idx, y in enumerate(y_values):
        scan = LineString([(minx - margin, y), (maxx + margin, y)])
        inter = poly_r.intersection(scan)

        candidates: List[LineString] = []
        if inter.is_empty:
            candidates = []
        elif isinstance(inter, LineString):
            candidates = [inter] if inter.length > 0 else []
        else:
            try:
                for g in list(inter.geoms):
                    if isinstance(g, LineString) and g.length > 0:
                        candidates.append(g)
            except Exception:
                candidates = []

        reverse_stripe = stripe_idx % 2 == 1
        candidates.sort(key=lambda g: g.bounds[0])
        if reverse_stripe:
            candidates.reverse()
        stripes.extend((candidate, reverse_stripe) for candidate in candidates)

    sampled_segments: List[List[Tuple[float, float]]] = []
    for seg, reverse_stripe in stripes:
        coords = sample_linestring(seg, sample_step_m)
        if not coords:
            continue
        if reverse_stripe:
            coords = list(reversed(coords))
        seg_r = LineString(coords)
        seg_w = affinity.rotate(seg_r, angle, origin=(center.x, center.y), use_radians=False)
        sampled_segments.append([(float(x), float(y)) for x, y in seg_w.coords])

    return sampled_segments


def coords_to_linestring(coords: List[Tuple[float, float]]) -> LineString:
    if len(coords) >= 2:
        return LineString(coords)
    return LineString()


def uncross_route(route: LineString, max_passes: int = 200) -> LineString:
    if route.is_empty:
        return route

    coords = list(route.coords)
    if len(coords) < 5:
        return route
    if len(coords) > 400:
        return route

    closed = coords[0] == coords[-1]
    for _ in range(max_passes):
        changed = False
        last_seg = len(coords) - 2
        for i in range(last_seg):
            a1, a2 = coords[i], coords[i + 1]
            s1 = LineString([a1, a2])
            for j in range(i + 2, last_seg + 1):
                if closed and i == 0 and j == last_seg:
                    continue
                b1, b2 = coords[j], coords[j + 1]
                s2 = LineString([b1, b2])
                inter = s1.intersection(s2)
                if inter.is_empty or getattr(inter, "length", 0.0) > 0:
                    continue
                if inter.geom_type not in ("Point", "MultiPoint"):
                    continue
                if inter.equals(LineString([a2, b1]).boundary):
                    continue
                coords[i + 1:j + 1] = reversed(coords[i + 1:j + 1])
                changed = True
                break
            if changed:
                break
        if not changed:
            break

    if closed:
        coords[-1] = coords[0]
    return coords_to_linestring(coords)


def simplify_route(route: LineString, tolerance_m: float) -> LineString:
    if route.is_empty or tolerance_m <= 0:
        return route

    coords = list(route.coords)
    if len(coords) < 3:
        return route

    start = coords[0]
    end = coords[-1]
    simplified = route.simplify(tolerance_m, preserve_topology=False)
    if simplified.is_empty or not isinstance(simplified, LineString):
        return route

    simple_coords = list(simplified.coords)
    if len(simple_coords) < 2:
        return route

    simple_coords[0] = start
    simple_coords[-1] = end
    return coords_to_linestring(simple_coords)


def coord_to_rc(transform: rasterio.Affine, x: float, y: float) -> Tuple[int, int]:
    col_f, row_f = (~transform) * (x, y)
    return int(round(row_f)), int(round(col_f))


def rc_to_coord(transform: rasterio.Affine, row: int, col: int) -> Tuple[float, float]:
    x, y = transform * (col + 0.5, row + 0.5)
    return float(x), float(y)


def in_bounds(mask: np.ndarray, row: int, col: int) -> bool:
    return 0 <= row < mask.shape[0] and 0 <= col < mask.shape[1]


def nearest_allowed_cell(mask: np.ndarray, start_rc: Tuple[int, int], max_radius: int = 8) -> Optional[Tuple[int, int]]:
    row0, col0 = start_rc
    if in_bounds(mask, row0, col0) and mask[row0, col0]:
        return row0, col0

    for radius in range(1, max_radius + 1):
        for row in range(row0 - radius, row0 + radius + 1):
            for col in range(col0 - radius, col0 + radius + 1):
                if max(abs(row - row0), abs(col - col0)) != radius:
                    continue
                if in_bounds(mask, row, col) and mask[row, col]:
                    return row, col
    return None


def line_allowed_xy(mask: np.ndarray,
                    transform: rasterio.Affine,
                    start_xy: Tuple[float, float],
                    end_xy: Tuple[float, float]) -> bool:
    length = math.hypot(end_xy[0] - start_xy[0], end_xy[1] - start_xy[1])
    if length == 0:
        row, col = coord_to_rc(transform, *start_xy)
        return in_bounds(mask, row, col) and bool(mask[row, col])

    cell_m = max(1e-6, min(abs(float(transform.a)), abs(float(transform.e))))
    steps = max(1, int(math.ceil(length / (0.5 * cell_m))))
    for idx in range(steps + 1):
        t = idx / steps
        x = start_xy[0] + t * (end_xy[0] - start_xy[0])
        y = start_xy[1] + t * (end_xy[1] - start_xy[1])
        row, col = coord_to_rc(transform, x, y)
        if not in_bounds(mask, row, col) or not mask[row, col]:
            return False
    return True


def line_allowed_rc(mask: np.ndarray,
                    transform: rasterio.Affine,
                    start_rc: Tuple[int, int],
                    end_rc: Tuple[int, int]) -> bool:
    return line_allowed_xy(
        mask,
        transform,
        rc_to_coord(transform, start_rc[0], start_rc[1]),
        rc_to_coord(transform, end_rc[0], end_rc[1]),
    )


def shortcut_mask_path(mask: np.ndarray,
                       transform: rasterio.Affine,
                       path: List[Tuple[int, int]]) -> List[Tuple[int, int]]:
    if len(path) <= 2:
        return path

    smoothed = [path[0]]
    idx = 0
    while idx < len(path) - 1:
        next_idx = len(path) - 1
        while next_idx > idx + 1:
            if line_allowed_rc(mask, transform, path[idx], path[next_idx]):
                break
            next_idx -= 1
        smoothed.append(path[next_idx])
        idx = next_idx
    return smoothed


def astar_mask_path(mask: np.ndarray, start_rc: Tuple[int, int], goal_rc: Tuple[int, int]) -> Optional[List[Tuple[int, int]]]:
    if start_rc == goal_rc:
        return [start_rc]

    moves = [
        (-1, -1, math.sqrt(2.0)),
        (-1, 0, 1.0),
        (-1, 1, math.sqrt(2.0)),
        (0, -1, 1.0),
        (0, 1, 1.0),
        (1, -1, math.sqrt(2.0)),
        (1, 0, 1.0),
        (1, 1, math.sqrt(2.0)),
    ]

    open_heap: List[Tuple[float, float, Tuple[int, int]]] = []
    heapq.heappush(open_heap, (0.0, 0.0, start_rc))
    came_from: Dict[Tuple[int, int], Tuple[int, int]] = {}
    g_score: Dict[Tuple[int, int], float] = {start_rc: 0.0}

    while open_heap:
        _, cur_g, current = heapq.heappop(open_heap)
        if current == goal_rc:
            path = [current]
            while current in came_from:
                current = came_from[current]
                path.append(current)
            path.reverse()
            return path
        if cur_g > g_score.get(current, float("inf")):
            continue

        row, col = current
        for drow, dcol, step_cost in moves:
            nr, nc = row + drow, col + dcol
            if not in_bounds(mask, nr, nc) or not mask[nr, nc]:
                continue
            if drow != 0 and dcol != 0:
                if not in_bounds(mask, row + drow, col) or not mask[row + drow, col]:
                    continue
                if not in_bounds(mask, row, col + dcol) or not mask[row, col + dcol]:
                    continue
            neighbor = (nr, nc)
            tentative_g = cur_g + step_cost
            if tentative_g >= g_score.get(neighbor, float("inf")):
                continue
            came_from[neighbor] = current
            g_score[neighbor] = tentative_g
            heur = math.hypot(goal_rc[0] - nr, goal_rc[1] - nc)
            heapq.heappush(open_heap, (tentative_g + heur, tentative_g, neighbor))

    return None


def append_mask_connector(route_coords: List[Tuple[float, float]],
                          start_xy: Tuple[float, float],
                          end_xy: Tuple[float, float],
                          traversal_mask: np.ndarray,
                          transform: rasterio.Affine,
                          max_snap_radius_cells: int = 8) -> bool:
    if start_xy == end_xy:
        return True

    start_rc = nearest_allowed_cell(traversal_mask, coord_to_rc(transform, *start_xy), max_radius=max_snap_radius_cells)
    end_rc = nearest_allowed_cell(traversal_mask, coord_to_rc(transform, *end_xy), max_radius=max_snap_radius_cells)
    if start_rc is None or end_rc is None:
        return False

    if line_allowed_xy(traversal_mask, transform, start_xy, end_xy):
        route_coords.append(end_xy)
        return True

    mask_path = astar_mask_path(traversal_mask, start_rc, end_rc)
    if not mask_path:
        return False
    mask_path = shortcut_mask_path(traversal_mask, transform, mask_path)

    connector: List[Tuple[float, float]] = [start_xy]
    for row, col in mask_path[1:-1]:
        connector.append(rc_to_coord(transform, row, col))
    connector.append(end_xy)

    route_coords.extend(connector[1:])
    return True


def connect_route_segments(segments: List[List[Tuple[float, float]]],
                           traversal_mask: np.ndarray,
                           transform: rasterio.Affine,
                           start_xy: Optional[Tuple[float, float]] = None) -> LineString:
    usable = [seg for seg in segments if len(seg) >= 2]
    if not usable:
        return LineString()

    first_idx = 0
    first_reverse = False
    if start_xy is not None:
        best_dist = float("inf")
        for idx, seg in enumerate(usable):
            d_start = math.hypot(seg[0][0] - start_xy[0], seg[0][1] - start_xy[1])
            d_end = math.hypot(seg[-1][0] - start_xy[0], seg[-1][1] - start_xy[1])
            if d_start < best_dist:
                first_idx = idx
                first_reverse = False
                best_dist = d_start
            if d_end < best_dist:
                first_idx = idx
                first_reverse = True
                best_dist = d_end

    first = list(usable.pop(first_idx))
    if first_reverse:
        first.reverse()
    remaining = usable
    coords = first
    current_end = coords[-1]

    while remaining:
        best_idx = 0
        best_reverse = False
        best_dist = float("inf")

        for idx, seg in enumerate(remaining):
            start = seg[0]
            end = seg[-1]
            dist_start = math.hypot(start[0] - current_end[0], start[1] - current_end[1])
            dist_end = math.hypot(end[0] - current_end[0], end[1] - current_end[1])

            if dist_start < best_dist:
                best_idx = idx
                best_reverse = False
                best_dist = dist_start
            if dist_end < best_dist:
                best_idx = idx
                best_reverse = True
                best_dist = dist_end

        seg = remaining.pop(best_idx)
        seg_coords = list(seg)
        if best_reverse:
            seg_coords.reverse()

        if coords[-1] != seg_coords[0]:
            connected = append_mask_connector(coords, coords[-1], seg_coords[0], traversal_mask, transform)
            if not connected:
                continue
        coords.extend(seg_coords[1:])
        current_end = coords[-1]

    return coords_to_linestring(coords)


def connect_route_segments_ordered(segments: List[List[Tuple[float, float]]],
                                   traversal_mask: np.ndarray,
                                   transform: rasterio.Affine,
                                   start_xy: Optional[Tuple[float, float]] = None) -> LineString:
    usable = [seg for seg in segments if len(seg) >= 2]
    if not usable:
        return LineString()

    forward = [list(seg) for seg in usable]
    reverse = [list(reversed(seg)) for seg in reversed(usable)]
    if start_xy is not None:
        d_forward = math.hypot(forward[0][0][0] - start_xy[0], forward[0][0][1] - start_xy[1])
        d_reverse = math.hypot(reverse[0][0][0] - start_xy[0], reverse[0][0][1] - start_xy[1])
        ordered = reverse if d_reverse < d_forward else forward
    else:
        ordered = forward

    coords = list(ordered[0])
    for seg_coords in ordered[1:]:
        if coords[-1] != seg_coords[0]:
            connected = append_mask_connector(coords, coords[-1], seg_coords[0], traversal_mask, transform)
            if not connected:
                continue
        coords.extend(seg_coords[1:])

    return coords_to_linestring(coords)


def estimate_segments_length(segments: List[List[Tuple[float, float]]]) -> float:
    length = 0.0
    for seg in segments:
        if len(seg) >= 2:
            length += float(LineString(seg).length)
    return length


def split_segments_by_length(segments: List[List[Tuple[float, float]]], route_count: int) -> List[List[List[Tuple[float, float]]]]:
    usable = [seg for seg in segments if len(seg) >= 2]
    route_count = max(1, min(route_count, len(usable))) if usable else 1
    groups: List[List[List[Tuple[float, float]]]] = [[] for _ in range(route_count)]
    group_lengths = [0.0 for _ in range(route_count)]

    for seg in sorted(usable, key=lambda s: LineString(s).length, reverse=True):
        idx = min(range(route_count), key=lambda i: group_lengths[i])
        groups[idx].append(seg)
        group_lengths[idx] += float(LineString(seg).length)

    return [group for group in groups if group]


def add_base_loop(route: LineString,
                  base: Tuple[float, float],
                  traversal_mask: np.ndarray,
                  transform: rasterio.Affine,
                  return_via_traversal: bool = True,
                  return_mask: Optional[np.ndarray] = None,
                  transit_mask: Optional[np.ndarray] = None) -> LineString:
    if route.is_empty:
        return route

    route_coords = list(route.coords)
    connector_mask = transit_mask if transit_mask is not None else traversal_mask
    transit_snap_radius = max(connector_mask.shape) if transit_mask is not None else 8
    coords = [base]
    connected = append_mask_connector(
        coords,
        base,
        route_coords[0],
        connector_mask,
        transform,
        max_snap_radius_cells=transit_snap_radius,
    )
    if not connected and connector_mask is not traversal_mask:
        connected = append_mask_connector(coords, base, route_coords[0], traversal_mask, transform)
    if connected:
        coords.extend(route_coords[1:])
    else:
        coords.extend(route_coords)
    returned = False
    if return_via_traversal:
        return_connector_mask = return_mask if return_mask is not None else connector_mask
        return_snap_radius = max(return_connector_mask.shape) if return_connector_mask is not traversal_mask else 8
        returned = append_mask_connector(
            coords,
            coords[-1],
            base,
            return_connector_mask,
            transform,
            max_snap_radius_cells=return_snap_radius,
        )
        if not returned and return_connector_mask is not traversal_mask:
            returned = append_mask_connector(coords, coords[-1], base, traversal_mask, transform)
    if not returned:
        if coords[-1] != base:
            coords.append(base)
    return coords_to_linestring(coords)


def build_route(polys: List[Polygon],
                traversal_mask: np.ndarray,
                transform: rasterio.Affine,
                sweep_m: float,
                sample_step_m: float,
                start_xy: Optional[Tuple[float, float]] = None) -> LineString:
    segments: List[List[Tuple[float, float]]] = []
    for poly in polys:
        segments.extend(lawnmower_segments(poly, sweep_m, sample_step_m))
    return connect_route_segments_ordered(segments, traversal_mask, transform, start_xy=start_xy)


def build_routes(polys: List[Polygon],
                 traversal_mask: np.ndarray,
                 transform: rasterio.Affine,
                 sweep_m: float,
                 sample_step_m: float,
                 max_route_m: float = 0.0,
                 base: Optional[Tuple[float, float]] = None) -> Dict[str, LineString]:
    segments: List[List[Tuple[float, float]]] = []
    for poly in polys:
        segments.extend(lawnmower_segments(poly, sweep_m, sample_step_m))
    if not segments:
        return {}

    route_count = 1
    if max_route_m and max_route_m > 0:
        estimated_length = estimate_segments_length(segments)
        route_count = max(1, int(math.ceil(estimated_length / max_route_m)))

    attempted_counts = set()
    max_auto_attempts = 4
    auto_attempts = 0
    while True:
        if route_count in attempted_counts:
            return routes if "routes" in locals() else {}
        attempted_counts.add(route_count)
        auto_attempts += 1

        groups = split_segments_by_length(segments, route_count)
        routes: Dict[str, LineString] = {}
        for idx, group in enumerate(groups):
            route = connect_route_segments(group, traversal_mask, transform)
            if base is not None:
                route = add_base_loop(route, base, traversal_mask, transform)
            if not route.is_empty:
                routes[f"UAV_{idx}"] = route

        if not routes:
            return {}
        if not max_route_m or max_route_m <= 0:
            return routes
        max_length = max(route.length for route in routes.values())
        if max_length <= max_route_m:
            return routes
        if route_count >= len([seg for seg in segments if len(seg) >= 2]):
            return routes
        if auto_attempts >= max_auto_attempts:
            return routes

        estimated_count = int(math.ceil(route_count * max_length / max_route_m))
        route_count = max(route_count + 1, estimated_count)


def partition_mask_by_columns(mask: np.ndarray, route_count: int) -> List[np.ndarray]:
    route_count = max(1, int(route_count))
    col_weights = np.sum(mask, axis=0)
    total = int(np.sum(col_weights))
    if total <= 0:
        return []

    partitions: List[np.ndarray] = []
    start_col = 0
    accum = 0.0
    target = total / route_count

    for col, weight in enumerate(col_weights):
        accum += float(weight)
        remaining_cols = mask.shape[1] - col - 1
        remaining_parts = route_count - len(partitions) - 1
        if remaining_parts > 0 and accum >= target and remaining_cols >= remaining_parts:
            part = np.zeros_like(mask, dtype=bool)
            part[:, start_col:col + 1] = mask[:, start_col:col + 1]
            if np.any(part):
                partitions.append(part)
            start_col = col + 1
            accum = 0.0

    part = np.zeros_like(mask, dtype=bool)
    part[:, start_col:] = mask[:, start_col:]
    if np.any(part):
        partitions.append(part)
    return partitions


def partition_mask_by_assigned_cells(mask: np.ndarray, route_count: int, iterations: int = 8) -> List[np.ndarray]:
    route_count = max(1, int(route_count))
    rows, cols = np.where(mask)
    if len(rows) == 0:
        return []

    route_count = min(route_count, len(rows))
    points = np.column_stack((rows.astype(np.float64), cols.astype(np.float64)))

    order = np.argsort(cols)
    seed_indices = []
    for idx in range(route_count):
        q = int(round((idx + 0.5) * (len(order) - 1) / route_count))
        seed_indices.append(order[q])
    centers = points[seed_indices]

    labels = np.zeros(len(points), dtype=np.int32)
    for _ in range(max(1, iterations)):
        distances = (points[:, None, 0] - centers[None, :, 0]) ** 2 + (points[:, None, 1] - centers[None, :, 1]) ** 2
        labels = np.argmin(distances, axis=1).astype(np.int32)

        new_centers = centers.copy()
        for idx in range(route_count):
            assigned = points[labels == idx]
            if len(assigned):
                new_centers[idx] = np.mean(assigned, axis=0)
        if np.allclose(new_centers, centers):
            break
        centers = new_centers

    partitions: List[np.ndarray] = []
    for idx in range(route_count):
        part = np.zeros_like(mask, dtype=bool)
        assigned = labels == idx
        if not np.any(assigned):
            continue
        part[rows[assigned], cols[assigned]] = True
        partitions.append(part)
    return partitions


def partition_mask_by_equal_columns(mask: np.ndarray, route_count: int) -> List[np.ndarray]:
    route_count = max(1, int(route_count))
    active_cols = np.where(np.any(mask, axis=0))[0]
    if len(active_cols) == 0:
        return []

    route_count = min(route_count, len(active_cols))
    chunks = np.array_split(active_cols, route_count)
    partitions: List[np.ndarray] = []
    for chunk in chunks:
        if len(chunk) == 0:
            continue
        part = np.zeros_like(mask, dtype=bool)
        part[:, int(chunk[0]):int(chunk[-1]) + 1] = mask[:, int(chunk[0]):int(chunk[-1]) + 1]
        if np.any(part):
            partitions.append(part)
    return partitions


def partition_base(partition_mask: np.ndarray,
                   transform: rasterio.Affine,
                   dst_bounds: Tuple[float, float, float, float]) -> Tuple[float, float]:
    rows, cols = np.where(partition_mask)
    if len(cols) == 0:
        return dst_bounds[0], dst_bounds[1]
    center_col = int(round(float(np.mean(cols))))
    bottom_row = int(np.max(rows))
    row = min(partition_mask.shape[0] - 1, bottom_row + 2)

    if partition_mask[row, center_col]:
        found = None
        max_radius = max(partition_mask.shape)
        for radius in range(1, max_radius + 1):
            for col in range(max(0, center_col - radius), min(partition_mask.shape[1], center_col + radius + 1)):
                candidate_row = min(partition_mask.shape[0] - 1, bottom_row + radius)
                if not partition_mask[candidate_row, col]:
                    found = (candidate_row, col)
                    break
            if found is not None:
                row, center_col = found
                break

    return rc_to_coord(transform, row, center_col)


def build_partitioned_routes(survey_mask: np.ndarray,
                             traversal_mask: np.ndarray,
                             transform: rasterio.Affine,
                             dst_bounds: Tuple[float, float, float, float],
                             res_m: float,
                             min_cells: int,
                             keep_largest_polygon: bool,
                             sweep_m: float,
                             sample_step_m: float,
                             max_route_m: float = 0.0,
                             forced_route_count: Optional[int] = None,
                             route_simplify_m: float = 0.0,
                             base_xy: Optional[Tuple[float, float]] = None,
                             add_base_to_route: bool = True) -> Dict[str, LineString]:
    cell_area = abs(transform.a * transform.e)
    estimated_coverage_m = float(np.sum(survey_mask) * cell_area / sweep_m) if sweep_m > 0 else 0.0
    route_count = 1
    if forced_route_count is not None and forced_route_count > 0:
        route_count = int(forced_route_count)
    elif max_route_m and max_route_m > 0:
        route_count = max(1, int(math.ceil(estimated_coverage_m / max_route_m)))

    max_parts = max(1, int(np.sum(np.any(survey_mask, axis=0))))
    base_transit_mask = traversal_mask & (~survey_mask)
    attempted_counts = set()
    last_routes: Dict[str, LineString] = {}
    auto_attempts = 0
    max_auto_attempts = 4
    while True:
        if route_count in attempted_counts:
            return last_routes
        attempted_counts.add(route_count)
        auto_attempts += 1

        partitions = partition_mask_by_equal_columns(survey_mask, route_count)
        routes: Dict[str, LineString] = {}
        survey_lengths: Dict[str, float] = {}

        for idx, partition in enumerate(partitions):
            partition_polys = mask_to_polygons(partition, transform, res_m, min_cells)
            partition_polys = pick_planning_polygons(partition_polys, keep_largest_polygon)
            if not partition_polys:
                continue

            base = base_xy if base_xy is not None else partition_base(partition, transform, dst_bounds)
            if not add_base_to_route:
                base = None
            route = build_route(partition_polys, traversal_mask, transform, sweep_m, sample_step_m, start_xy=base)
            survey_length = float(route.length)
            if add_base_to_route:
                route = add_base_loop(
                    route,
                    base,
                    traversal_mask,
                    transform,
                    return_via_traversal=True,
                    return_mask=base_transit_mask,
                    transit_mask=base_transit_mask,
                )
            route = simplify_route(route, route_simplify_m)
            route = uncross_route(route)
            route = simplify_route(route, route_simplify_m)
            route = uncross_route(route)
            if not route.is_empty:
                uav_id = f"UAV_{idx}"
                routes[uav_id] = route
                survey_lengths[uav_id] = survey_length

        if not routes:
            if last_routes:
                return last_routes
            if forced_route_count is None and max_route_m and max_route_m > 0 and route_count > 1:
                route_count = 1
                continue
            return {}
        last_routes = routes
        if forced_route_count is not None and forced_route_count > 0:
            return routes
        if not max_route_m or max_route_m <= 0:
            return routes
        max_budget_length = (
            max(survey_lengths.values())
            if survey_lengths
            else max(route.length for route in routes.values())
        )
        if max_budget_length <= max_route_m:
            return routes
        if route_count >= max_parts:
            return routes
        if auto_attempts >= max_auto_attempts:
            return routes

        estimated_count = int(math.ceil(route_count * max_budget_length / max_route_m))
        route_count = max(route_count + 1, estimated_count)
        route_count = min(route_count, max_parts)


def to_geojson_featurecollection_lines(lines: List[LineString],
                                       props: Optional[Dict] = None,
                                       ids: Optional[List[str]] = None) -> Dict:
    feats = []
    for idx, ls in enumerate(lines):
        feature_props = {**(props or {}), "id": idx}
        if ids is not None:
            feature_props["uav"] = ids[idx]
            feature_props["UAV_ID"] = ids[idx]
        feats.append({
            "type": "Feature",
            "properties": feature_props,
            "geometry": mapping(ls),
        })
    return {"type": "FeatureCollection", "features": feats}


def to_geojson_featurecollection_polys(polys: List[Polygon], props: Optional[Dict] = None) -> Dict:
    feats = []
    for idx, p in enumerate(polys):
        feats.append({
            "type": "Feature",
            "properties": {**(props or {}), "id": idx},
            "geometry": mapping(p),
        })
    return {"type": "FeatureCollection", "features": feats}


def write_json(path: str, obj: Dict) -> None:
    ensure_dir(os.path.dirname(path))
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2)


def transform_linestring(ls: LineString, transformer: Transformer) -> LineString:
    if ls.is_empty:
        return ls
    xs, ys = ls.xy
    x2, y2 = transformer.transform(list(xs), list(ys))
    return LineString(list(zip(x2, y2)))


def transform_polygon(poly: Polygon, transformer: Transformer) -> Polygon:
    if poly.is_empty:
        return poly

    def tx_coords(coords):
        xs = [c[0] for c in coords]
        ys = [c[1] for c in coords]
        x2, y2 = transformer.transform(xs, ys)
        return list(zip(x2, y2))

    exterior = tx_coords(list(poly.exterior.coords))
    interiors = [tx_coords(list(r.coords)) for r in poly.interiors]
    return Polygon(exterior, interiors)


def write_csv_points(path: str, coords: List[Tuple[float, float]], header: Tuple[str, str]) -> None:
    ensure_dir(os.path.dirname(path))
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"{header[0]},{header[1]}\n")
        for x, y in coords:
            f.write(f"{x:.8f},{y:.8f}\n")

def reproject_for_plot(src_arr: np.ndarray,
                       src_transform: rasterio.Affine,
                       src_crs: str,
                       dst_crs: str,
                       dst_transform: Optional[rasterio.Affine] = None,
                       dst_shape: Optional[Tuple[int, int]] = None,
                       resampling: Resampling = Resampling.bilinear) -> Tuple[np.ndarray, rasterio.Affine]:
    """
    Reproject an in-memory raster to a target CRS for plotting.
    If dst_transform and dst_shape are provided, they are reused for consistent alignment
    across all plot layers (raw/threshold/sigma/etc).
    """
    if dst_transform is None or dst_shape is None:
        left, bottom, right, top = array_bounds(src_arr.shape[0], src_arr.shape[1], src_transform)
        dst_transform, dst_w, dst_h = calculate_default_transform(
            src_crs, dst_crs, src_arr.shape[1], src_arr.shape[0], left, bottom, right, top
        )
    else:
        dst_h, dst_w = dst_shape

    dst = np.zeros((dst_h, dst_w), dtype=np.float32)
    reproject(
        source=src_arr,
        destination=dst,
        src_transform=src_transform,
        src_crs=src_crs,
        dst_transform=dst_transform,
        dst_crs=dst_crs,
        resampling=resampling,
        num_threads=2,
    )
    dst = np.nan_to_num(dst, nan=0.0, posinf=0.0, neginf=0.0)
    return dst.astype(np.float32), dst_transform



def run_one(src_tif: str, out_dir: str, name: str, params: RunParams) -> None:
    scenario_dir = os.path.join(out_dir, name)
    ensure_dir(scenario_dir)

    src_arr, src_transform, src_crs, src_bounds = read_src_array(src_tif)

    raw3035, dst_transform, dst_bounds = reproject_to_3035(src_arr, src_transform, params.res_m, src_bounds)

    # raw_max = float(np.max(raw3035)) if raw3035.size else 0.0
    # thr = float(params.p_floor * raw_max)
    #
    # # Binary thresholded map (0/1). This is what most users expect from "thresholded".
    # # NOTE: We use a strict '>' so cells exactly on threshold become 0.
    # th = (raw3035 > thr).astype(np.float32)
    #
    # # Smooth the binary map to obtain a continuous field in [0,1] for entropy computation.
    # sm = gaussian_smooth(th, params.smooth_sigma_m, params.res_m)

    raw_max = float(np.max(raw3035)) if raw3035.size else 0.0
    thr = float(params.p_floor * raw_max)
    th = raw3035.copy()
    th[th <= thr] = 0.0

    sm = gaussian_smooth(th, params.smooth_sigma_m, params.res_m)
    sigma = bernoulli_entropy(sm)

    sigma_max = float(np.max(sigma)) if sigma.size else 0.0
    if params.sigma_quantile is not None:
        q = float(params.sigma_quantile)
        q = max(0.0, min(1.0, q))
        sigma_thr = float(np.quantile(sigma, q))
    else:
        sigma_thr = float(params.sigma_floor_frac * sigma_max)
    uncertainty_mask, hazard_mask, mask = build_planning_masks(
        raw3035,
        sigma,
        sigma_thr,
        params.hazard_mode,
        params.hazard_prob_thr,
        params.res_m,
        params.hazard_buffer_m,
        params.survey_prob_min,
        params.survey_prob_max,
    )
    traversal_mask = ~hazard_mask if params.hazard_mode == "avoid" else np.ones_like(mask, dtype=bool)

    polys = mask_to_polygons(mask, dst_transform, params.res_m, params.min_cells)
    plan_polys = pick_planning_polygons(polys, params.keep_largest_polygon)
    if not plan_polys:
        raise RuntimeError(
            f"No valid planning polygon extracted for {name}. "
            f"Try lowering --sigma-floor-frac or --sigma-quantile, lowering --hazard-prob-thr, or lowering --min-cells."
        )

    base_xy = None
    if params.base_lon is not None and params.base_lat is not None:
        base_xy = Transformer.from_crs(SRC_CRS, DST_CRS, always_xy=True).transform(
            float(params.base_lon),
            float(params.base_lat),
        )

    routes3035 = build_partitioned_routes(
        mask,
        traversal_mask,
        dst_transform,
        dst_bounds,
        params.res_m,
        params.min_cells,
        params.keep_largest_polygon,
        params.sweep_m,
        params.sample_step_m,
        params.max_route_m,
        params.forced_uav_count,
        params.route_simplify_m,
        base_xy,
        params.add_base_to_route,
    )
    if not routes3035:
        route3035 = LineString()
    else:
        route3035 = LineString([pt for route in routes3035.values() for pt in route.coords])

    to4326 = Transformer.from_crs(DST_CRS, SRC_CRS, always_xy=True)
    plan_polys_4326 = [transform_polygon(poly, to4326) for poly in plan_polys]
    routes4326 = {uav_id: transform_linestring(route, to4326) for uav_id, route in routes3035.items()}
    route4326 = transform_linestring(route3035, to4326)

    # --- EPSG:4326 diagnostic plots (lon/lat) ---
    raw4326, tr4326 = reproject_for_plot(raw3035, dst_transform, DST_CRS, SRC_CRS, resampling=Resampling.bilinear)
    dst_shape = raw4326.shape

    th4326, _ = reproject_for_plot(th, dst_transform, DST_CRS, SRC_CRS, dst_transform=tr4326, dst_shape=dst_shape,
                                   resampling=Resampling.bilinear)
    # th4326, _ = reproject_for_plot(
    #     th, dst_transform, DST_CRS, SRC_CRS,
    #     dst_transform=tr4326, dst_shape=dst_shape,
    #     resampling=Resampling.nearest
    # )

    sm4326, _ = reproject_for_plot(sm, dst_transform, DST_CRS, SRC_CRS, dst_transform=tr4326, dst_shape=dst_shape,
                                   resampling=Resampling.bilinear)
    sg4326, _ = reproject_for_plot(sigma, dst_transform, DST_CRS, SRC_CRS, dst_transform=tr4326, dst_shape=dst_shape,
                                   resampling=Resampling.bilinear)
    uncertainty4326, _ = reproject_for_plot(uncertainty_mask.astype(np.float32), dst_transform, DST_CRS, SRC_CRS,
                                            dst_transform=tr4326, dst_shape=dst_shape, resampling=Resampling.nearest)
    hazard4326, _ = reproject_for_plot(hazard_mask.astype(np.float32), dst_transform, DST_CRS, SRC_CRS,
                                       dst_transform=tr4326, dst_shape=dst_shape, resampling=Resampling.nearest)
    mk4326, _ = reproject_for_plot(mask.astype(np.float32), dst_transform, DST_CRS, SRC_CRS, dst_transform=tr4326,
                                   dst_shape=dst_shape, resampling=Resampling.nearest)

    xlabel = "Longitude (deg) / EPSG:4326"
    ylabel = "Latitude (deg) / EPSG:4326"

    plot_raster(os.path.join(scenario_dir, "00_raw_epsg4326.png"), raw4326, tr4326, f"{name}: raw (EPSG:4326)", xlabel,
                ylabel, dpi=600, pad_inches=0.0)
    plot_raster(os.path.join(scenario_dir, "01_thresholded_epsg4326.png"), th4326, tr4326,
                f"{name}: thresholded (EPSG:4326)", xlabel, ylabel, dpi=600, pad_inches=0.0)
    plot_raster(os.path.join(scenario_dir, "02_smoothed_epsg4326.png"), sm4326, tr4326, f"{name}: smoothed (EPSG:4326)",
                xlabel, ylabel, dpi=600, pad_inches=0.0)
    plot_raster(os.path.join(scenario_dir, "03_entropy_sigma_epsg4326.png"), sg4326, tr4326,
                f"{name}: entropy sigma (EPSG:4326)", xlabel, ylabel, dpi=600, pad_inches=0.0)
    plot_raster(os.path.join(scenario_dir, "04a_uncertainty_mask_epsg4326.png"), uncertainty4326, tr4326,
                f"{name}: uncertainty mask (EPSG:4326)", xlabel, ylabel, dpi=600, pad_inches=0.0)
    plot_raster(os.path.join(scenario_dir, "04b_hazard_mask_epsg4326.png"), hazard4326, tr4326,
                f"{name}: {params.hazard_name} mask (EPSG:4326)", xlabel, ylabel, dpi=600, pad_inches=0.0)
    plot_raster(os.path.join(scenario_dir, "04c_survey_mask_epsg4326.png"), mk4326, tr4326,
                f"{name}: survey mask (EPSG:4326)", xlabel, ylabel, dpi=600, pad_inches=0.0)

    plot_raster(os.path.join(scenario_dir, "05_subregions_overlay_epsg4326.png"), sg4326, tr4326,
                f"{name}: subregion(s) (EPSG:4326)",
                xlabel, ylabel, overlay_polys=plan_polys_4326, dpi=600, pad_inches=0.0)

    plot_raster(os.path.join(scenario_dir, "06_routes_overlay_epsg4326.png"), sg4326, tr4326,
                f"{name}: route overlay (EPSG:4326)",
                xlabel, ylabel, overlay_polys=plan_polys_4326, overlay_lines=[route4326], dpi=600, pad_inches=0.0)

    np.save(os.path.join(scenario_dir, "00_raw_epsg3035_yx.npy"), raw3035)
    np.save(os.path.join(scenario_dir, "01_thresholded_epsg3035_yx.npy"), th)
    np.save(os.path.join(scenario_dir, "02_smoothed_epsg3035_yx.npy"), sm)
    np.save(os.path.join(scenario_dir, "03_entropy_sigma_epsg3035_yx.npy"), sigma)
    np.save(os.path.join(scenario_dir, "04a_uncertainty_mask.npy"), uncertainty_mask.astype(np.uint8))
    np.save(os.path.join(scenario_dir, "04b_hazard_mask.npy"), hazard_mask.astype(np.uint8))
    np.save(os.path.join(scenario_dir, "04c_survey_mask.npy"), mask.astype(np.uint8))

    write_geotiff(os.path.join(scenario_dir, "00_raw_epsg3035.tif"), raw3035, dst_transform, DST_CRS)
    write_geotiff(os.path.join(scenario_dir, "01_thresholded_epsg3035.tif"), th, dst_transform, DST_CRS)
    write_geotiff(os.path.join(scenario_dir, "02_smoothed_epsg3035.tif"), sm, dst_transform, DST_CRS)
    write_geotiff(os.path.join(scenario_dir, "03_entropy_sigma_epsg3035.tif"), sigma, dst_transform, DST_CRS)
    write_geotiff(os.path.join(scenario_dir, "04a_uncertainty_mask_epsg3035.tif"), uncertainty_mask.astype(np.float32), dst_transform, DST_CRS)
    write_geotiff(os.path.join(scenario_dir, "04b_hazard_mask_epsg3035.tif"), hazard_mask.astype(np.float32), dst_transform, DST_CRS)
    write_geotiff(os.path.join(scenario_dir, "04c_survey_mask_epsg3035.tif"), mask.astype(np.float32), dst_transform, DST_CRS)

    write_json(os.path.join(scenario_dir, "05_subregions_epsg3035.geojson"),
               to_geojson_featurecollection_polys(plan_polys, props={"name": name, "crs": DST_CRS}))
    write_json(os.path.join(scenario_dir, "05_subregions_epsg4326.geojson"),
               to_geojson_featurecollection_polys(plan_polys_4326, props={"name": name, "crs": SRC_CRS}))

    write_json(os.path.join(scenario_dir, "06_routes_epsg3035.geojson"),
               to_geojson_featurecollection_lines(
                   list(routes3035.values()),
                   props={"name": name, "crs": DST_CRS},
                   ids=list(routes3035.keys()),
               ))
    write_json(os.path.join(scenario_dir, "06_routes_epsg4326.geojson"),
               to_geojson_featurecollection_lines(
                   list(routes4326.values()),
                   props={"name": name, "crs": SRC_CRS},
                   ids=list(routes4326.keys()),
               ))

    for uav_id, route in routes3035.items():
        write_csv_points(os.path.join(scenario_dir, f"06_route_{uav_id}_epsg3035.csv"),
                         list(route.coords), header=("easting_m", "northing_m"))
    for uav_id, route in routes4326.items():
        write_csv_points(os.path.join(scenario_dir, f"06_route_{uav_id}_epsg4326.csv"),
                         list(route.coords), header=("lon", "lat"))

    plot_raster(os.path.join(scenario_dir, "00_raw_epsg3035.png"), raw3035, dst_transform, f"{name}: raw (EPSG:3035)")
    plot_raster(os.path.join(scenario_dir, "01_thresholded_epsg3035.png"), th, dst_transform, f"{name}: thresholded")
    plot_raster(os.path.join(scenario_dir, "02_smoothed_epsg3035.png"), sm, dst_transform, f"{name}: smoothed")
    plot_raster(os.path.join(scenario_dir, "03_entropy_sigma_epsg3035.png"), sigma, dst_transform, f"{name}: entropy sigma")
    plot_raster(os.path.join(scenario_dir, "04a_uncertainty_mask.png"), uncertainty_mask.astype(np.float32), dst_transform, f"{name}: uncertainty mask")
    plot_raster(os.path.join(scenario_dir, "04b_hazard_mask.png"), hazard_mask.astype(np.float32), dst_transform, f"{name}: {params.hazard_name} mask")
    plot_raster(os.path.join(scenario_dir, "04c_survey_mask.png"), mask.astype(np.float32), dst_transform, f"{name}: survey mask")
    plot_raster(os.path.join(scenario_dir, "05_subregions_overlay.png"), sigma, dst_transform, f"{name}: subregion(s)",
                overlay_polys=plan_polys)
    plot_raster(os.path.join(scenario_dir, "06_routes_overlay.png"), sigma, dst_transform, f"{name}: route overlay",
                overlay_polys=plan_polys, overlay_lines=[route3035])

    report = {
        "name": name,
        "src_tif": os.path.abspath(src_tif),
        "src_crs": src_crs,
        "src_bounds_lonlat": {"left": src_bounds[0], "bottom": src_bounds[1], "right": src_bounds[2], "top": src_bounds[3]},
        "dst_crs": DST_CRS,
        "dst_bounds_3035": {"minx": dst_bounds[0], "miny": dst_bounds[1], "maxx": dst_bounds[2], "maxy": dst_bounds[3]},
        "grid": {"res_m": params.res_m, "height": int(raw3035.shape[0]), "width": int(raw3035.shape[1])},
        "thresholds": {
            "p_floor": params.p_floor,
            "p_threshold_value": thr,
            "hazard_mode": params.hazard_mode,
            "hazard_name": params.hazard_name,
            "hazard_prob_thr": params.hazard_prob_thr,
            "hazard_buffer_m": params.hazard_buffer_m,
            "survey_prob_min": params.survey_prob_min,
            "survey_prob_max": params.survey_prob_max,
            "sigma_floor_frac": params.sigma_floor_frac,
            "sigma_quantile": params.sigma_quantile,
            "sigma_threshold_value": sigma_thr,
        },
        "smoothing": {"smooth_sigma_m": params.smooth_sigma_m, "smooth_sigma_px": params.smooth_sigma_m / params.res_m},
        "mask": {
            "min_cells": params.min_cells,
            "min_area_m2": params.min_cells * (params.res_m ** 2),
            "uncertainty_fraction": float(np.mean(uncertainty_mask)) if uncertainty_mask.size else 0.0,
            "hazard_fraction": float(np.mean(hazard_mask)) if hazard_mask.size else 0.0,
            "survey_fraction": float(np.mean(mask)) if mask.size else 0.0,
            "planning_polygons": len(plan_polys),
        },
        "route": {
            "uav_count": len(routes3035),
            "sweep_m": params.sweep_m,
            "sample_step_m": params.sample_step_m,
            "max_route_m": params.max_route_m,
            "forced_uav_count": params.forced_uav_count,
            "route_simplify_m": params.route_simplify_m,
            "base_lon": params.base_lon,
            "base_lat": params.base_lat,
            "points": int(sum(len(route.coords) for route in routes3035.values())),
            "length_m": float(sum(route.length for route in routes3035.values())),
            "routes": {
                uav_id: {
                    "points": int(len(route.coords)),
                    "length_m": float(route.length),
                }
                for uav_id, route in routes3035.items()
            },
        },
    }
    write_json(os.path.join(scenario_dir, "report.json"), report)


def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tifs", nargs="+", required=True, help="One or more input GeoTIFF paths (EPSG:4326).")
    ap.add_argument("--outdir", required=True, help="Output directory.")
    ap.add_argument("--names", nargs="*", default=None,
                    help="Optional names for each tif (e.g., flood fire). If omitted, uses file stems.")
    ap.add_argument("--res-m", type=float, default=5.0, help="Target grid resolution in meters (EPSG:3035).")
    ap.add_argument("--p-floor", type=float, default=0.10, help="Probability floor as fraction of max (<= floor*max -> 0).")
    ap.add_argument("--hazard-mode", choices=("avoid", "none"), default="avoid",
                    help="How to use the source field as a hazard mask: 'avoid' excludes high-probability cells from survey/transit; 'none' ignores hazard exclusion.")
    ap.add_argument("--hazard-name", type=str, default="hazard",
                    help="Label used in plots/reports for the hazard mask, e.g. fire or flood.")
    ap.add_argument("--hazard-prob-thr", "--fire-prob-thr", dest="hazard_prob_thr", type=float, default=0.60,
                    help="Absolute hazard-probability threshold in [0,1]; used when --hazard-mode=avoid.")
    ap.add_argument("--hazard-buffer-m", type=float, default=100.0,
                    help="Buffer around hazard cells, in meters, excluded from survey and transit.")
    ap.add_argument("--survey-prob-min", type=float, default=0.35,
                    help="Optional minimum source probability to include in the survey mask.")
    ap.add_argument("--survey-prob-max", type=float, default=0.60,
                    help="Optional maximum source probability to include in the survey mask; cells at or above this value are skipped.")
    ap.add_argument("--smooth-sigma-m", type=float, default=15.0, help="Gaussian smoothing sigma in meters.")
    ap.add_argument("--sigma-floor-frac", type=float, default=0.10,
                    help="Sigma threshold as fraction of sigma max (ignored if --sigma-quantile is set).")
    ap.add_argument("--sigma-quantile", type=float, default=None,
                    help="Sigma threshold quantile in [0,1], e.g. 0.90 (overrides --sigma-floor-frac).")
    ap.add_argument("--min-cells", type=int, default=9, help="Minimum connected cells to keep in polygonization.")
    ap.add_argument("--sweep-m", type=float, default=75.0, help="Coverage sweep spacing in meters.")
    ap.add_argument("--sample-step-m", type=float, default=10.0, help="Inter-point sampling step along stripes in meters.")
    ap.add_argument("--max-route-m", type=float, default=0.0,
                    help="Maximum planned route length per UAV in meters. Use <=0 to force a single UAV route.")
    ap.add_argument("--uav-count", type=int, default=None,
                    help="Optional exact number of UAV routes to generate. Overrides --max-route-m when >0.")
    ap.add_argument("--route-simplify-m", type=float, default=0.0,
                    help="Douglas-Peucker simplification tolerance in meters for smoother route connectors. Use 0 to disable.")
    ap.add_argument("--base-lon", type=float, default=None,
                    help="Optional common launch/return longitude in EPSG:4326 for all UAV routes.")
    ap.add_argument("--base-lat", type=float, default=None,
                    help="Optional common launch/return latitude in EPSG:4326 for all UAV routes.")
    ap.add_argument("--keep-largest-polygon", action="store_true", help="If multiple polygons exist, keep only the largest.")
    ap.add_argument("--no-base", action="store_true", help="Do not prepend base point (bottom-left) to the route.")
    return ap.parse_args()


def main() -> None:
    args = parse_args()
    ensure_dir(args.outdir)

    tifs = args.tifs
    names = args.names if args.names else []
    if names and len(names) != len(tifs):
        raise ValueError("--names must have the same length as --tifs (or be omitted).")
    if not names:
        names = [os.path.splitext(os.path.basename(p))[0] for p in tifs]

    params = RunParams(
        res_m=float(args.res_m),
        p_floor=float(args.p_floor),
        hazard_mode=str(args.hazard_mode),
        hazard_name=str(args.hazard_name),
        hazard_prob_thr=float(args.hazard_prob_thr),
        hazard_buffer_m=float(args.hazard_buffer_m),
        survey_prob_min=float(args.survey_prob_min) if args.survey_prob_min is not None else None,
        survey_prob_max=float(args.survey_prob_max) if args.survey_prob_max is not None else None,
        smooth_sigma_m=float(args.smooth_sigma_m),
        sigma_floor_frac=float(args.sigma_floor_frac),
        sigma_quantile=float(args.sigma_quantile) if args.sigma_quantile is not None else None,
        min_cells=int(args.min_cells),
        sweep_m=float(args.sweep_m),
        sample_step_m=float(args.sample_step_m),
        max_route_m=float(args.max_route_m),
        forced_uav_count=int(args.uav_count) if args.uav_count is not None and int(args.uav_count) > 0 else None,
        route_simplify_m=float(args.route_simplify_m),
        base_lon=float(args.base_lon) if args.base_lon is not None else None,
        base_lat=float(args.base_lat) if args.base_lat is not None else None,
        keep_largest_polygon=bool(args.keep_largest_polygon),
        add_base_to_route=not bool(args.no_base),
    )

    with open(os.path.join(args.outdir, "run_config.json"), "w", encoding="utf-8") as f:
        json.dump({"params": asdict(params), "dst_crs": DST_CRS, "src_crs": SRC_CRS}, f, indent=2)

    for tif, name in zip(tifs, names):
        run_one(tif, args.outdir, name, params)


if __name__ == "__main__":
    main()


"""
occupancy_grid_map_Fire_20250619_110949.tif
occupancy_grid_map_Fire_20250619_111951.tif

python3 generate_tema_outputs_local.py \
  --tifs /home/grvc/Desktop/Information_fusion_paper/USE_937dea1941e88d54f76ad4182edf4007/occupancy_grid_map_Flood_20251105_102454.tif \
        /home/grvc/Desktop/Information_fusion_paper/USE_Sardinia_real_fire/occupancy_grid_map_Fire_20250619_111951.tif \
  --names flood fire \
  --outdir ./tema_planning_outputs_nodownsample \
  --res-m 5 \
  --p-floor 0.10 \
  --smooth-sigma-m 15 \
  --sigma-quantile 0.60 \
  --min-cells 9 \
  --sweep-m 50 \
  --sample-step-m 10 \
  --keep-largest-polygon
  
  
python3 generate_tema_outputs_local.py \
  --tifs /home/grvc/Desktop/Information_fusion_paper/USE_937dea1941e88d54f76ad4182edf4007/occupancy_grid_map_Flood_20251105_102454.tif \
        /home/grvc/Desktop/Information_fusion_paper/USE_Sardinia_real_fire/occupancy_grid_map_Fire_20250619_111951.tif \
  --names flood fire \
  --outdir ./tema_planning_outputs_nodownsample \
  --res-m 5 \
  --p-floor 0.10 \
  --smooth-sigma-m 15 \
  --sigma-quantile 0.55 \
  --min-cells 9 \
  --sweep-m 50 \
  --sample-step-m 10 \
  --keep-largest-polygon
"""
