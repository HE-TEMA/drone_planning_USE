from modules.environment import load_OG_from_tif, latlong2EU
from modules.geo import dump_collection_to_geojson, routes_to_collection
from modules.cpp.mcpp import plan_route
from modules.probability import compute_entropy_matrix
from .minio_client import MinIOClient
from modules import solver as SO
from modules.uavs import UAV_Team, UAV_Model, UAV
import numpy as np
import scipy
from datetime import datetime, timezone
import logging
import requests
from shapely import LineString, Polygon, get_parts, Point
import json
import tempfile
from itertools import chain
import os
from flask import Flask, request, jsonify
from .config import AppConfiguration
from .ngsi_ld_client import NGSILDClient
from modules.log_formatter import get_default_stream_handler
import threading
from concurrent.futures import ThreadPoolExecutor
import time
import shutil
from flask_socketio import SocketIO
import re
from datetime import datetime, timezone
from typing import Optional, Tuple



logging.basicConfig(encoding="utf-8", level=logging.DEBUG, handlers=[get_default_stream_handler()])
logger = logging.getLogger(__name__)

_TS_RE = re.compile(r'(\d{8})_(\d{6})(?=\D*$)')


config = AppConfiguration()
notification_endpoint = '/' + config.NOTIFY_ENDPOINT.strip('/')

if config.APPLICATION_ROOT.strip('/') == "":
    application_root = ""
    if config.PUBLIC_IP == "":
        notify_endpoint_url = f"https:/{notification_endpoint}"+"/"
    else:
        notify_endpoint_url = f"https://{config.PUBLIC_IP}{notification_endpoint}"+"/"
else:
    application_root = '/' + config.APPLICATION_ROOT.strip('/')
    if config.PUBLIC_IP == "":
        notify_endpoint_url = f"https:/{application_root}{notification_endpoint}"+"/"
    else:
        notify_endpoint_url = f"https://{config.PUBLIC_IP}{application_root}{notification_endpoint}"+"/"

print(notify_endpoint_url)
status_address = application_root+"/status/"

# notification_endpoint = '/' + config.NOTIFY_ENDPOINT.strip('/')
# ######################################################
# application_root = '/' + config.APPLICATION_ROOT.strip('/') if config.APPLICATION_ROOT.strip('/') else ''
# if not config.PUBLIC_IP:
#     base = ''
# else:
#     base = f"https://{config.PUBLIC_IP}"
#
# notify_endpoint_url = f"{base}{application_root}{notification_endpoint}/"
# status_address = f"{application_root}/status/"


# Thread-safe application state
class AppState:
    def __init__(self):
        self.status = "inactive"
        self.last_notification = {}
        self.current_bm_id = None
        self.common_bases_by_bm_id = {}
        self.multi_uav_by_bm_id = {}
        self.uav_counts_by_bm_id = {}
        self.sweep_m_by_bm_id = {}
        self.lock = threading.RLock()

    def set_status(self, status: str):
        allowed_states = ["inactive", "computing", "error"]
        with self.lock:
            if status in allowed_states:
                self.status = status
                logger.debug(f"App status changed to: {status}")
            else:
                logger.error(f"Invalid App status: {status}")

    def get_status(self) -> str:
        with self.lock:
            return self.status

    def set_last_notification(self, notification: dict):
        with self.lock:
            self.last_notification = notification

    def get_last_notification(self) -> dict:
        with self.lock:
            return self.last_notification.copy()

    def set_bm_id(self, bm_id: str):
        with self.lock:
            self.current_bm_id = bm_id

    def get_bm_id(self):
        with self.lock:
            return self.current_bm_id

    def set_common_base(self, bm_id: str, base_lon: float, base_lat: float):
        with self.lock:
            self.common_bases_by_bm_id[bm_id] = (float(base_lon), float(base_lat))

    def get_common_base(self, bm_id: str):
        with self.lock:
            return self.common_bases_by_bm_id.get(bm_id)

    def set_multi_uav(self, bm_id: str, enabled: bool):
        with self.lock:
            self.multi_uav_by_bm_id[bm_id] = bool(enabled)

    def get_multi_uav(self, bm_id: str) -> bool:
        with self.lock:
            return bool(self.multi_uav_by_bm_id.get(bm_id, False))

    def set_uav_count(self, bm_id: str, count: Optional[int]):
        with self.lock:
            if count is None:
                self.uav_counts_by_bm_id.pop(bm_id, None)
            else:
                self.uav_counts_by_bm_id[bm_id] = int(count)

    def get_uav_count(self, bm_id: str) -> Optional[int]:
        with self.lock:
            return self.uav_counts_by_bm_id.get(bm_id)

    def set_sweep_m(self, bm_id: str, sweep_m: Optional[float]):
        with self.lock:
            if sweep_m is None:
                self.sweep_m_by_bm_id.pop(bm_id, None)
            else:
                self.sweep_m_by_bm_id[bm_id] = float(sweep_m)

    def get_sweep_m(self, bm_id: str) -> Optional[float]:
        with self.lock:
            return self.sweep_m_by_bm_id.get(bm_id)


# Custom Flask application class
class ServerApp(Flask):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.state = AppState()
        self.executor = ThreadPoolExecutor(max_workers=3, thread_name_prefix="route_processor")
        self.health_check_thread = None
        self.subscription_refresh_thread = None
        self.running = True

    def shutdown(self):
        """Gracefully shutdown the application"""
        logger.info("Shutting down application...")
        self.running = False
        self.executor.shutdown(wait=True)
        if self.health_check_thread and self.health_check_thread.is_alive():
            self.health_check_thread.join(timeout=5)
        if self.subscription_refresh_thread and self.subscription_refresh_thread.is_alive():
            self.subscription_refresh_thread.join(timeout=5)

# Initialize Flask app
app = ServerApp(__name__)


def _ngsi_value(value):
    if isinstance(value, dict) and "value" in value:
        return value.get("value")
    return value


def _attr_value(entity: dict, name: str):
    return _ngsi_value(entity.get(name))


def _uav_settings_value(entity: dict) -> dict:
    value = _ngsi_value(_attr_value(entity, "uav"))
    return value if isinstance(value, dict) else {}


def _lonlat_from_value(value) -> Optional[Tuple[float, float]]:
    value = _ngsi_value(value)
    if value is None:
        return None
    if isinstance(value, str):
        parts = [part.strip() for part in value.split(",")]
        if len(parts) >= 2:
            try:
                value = (float(parts[0]), float(parts[1]))
            except ValueError:
                return None
    if isinstance(value, dict):
        if value.get("type") == "Point":
            coords = value.get("coordinates")
            if isinstance(coords, list) and len(coords) >= 2:
                return float(coords[0]), float(coords[1])
        lon = value.get("lon", value.get("longitude", value.get("lng")))
        lat = value.get("lat", value.get("latitude"))
        if lon is not None and lat is not None:
            return float(lon), float(lat)
    if isinstance(value, (list, tuple)) and len(value) >= 2:
        first = float(value[0])
        second = float(value[1])
        if abs(first) <= 90 and (abs(second) > 90 or abs(first) > abs(second)):
            return second, first
        return first, second
    return None


def extract_common_base(entity: dict) -> Optional[Tuple[float, float]]:
    """Read optional common UAV base as lon/lat from a notification/entity."""
    uav_settings = _uav_settings_value(entity)
    for attr in ("common_base", "commonBase", "base", "uav_base", "uavBase", "launch_point", "launchPoint"):
        point = _lonlat_from_value(_ngsi_value(uav_settings.get(attr)))
        if point is not None:
            return point

    for attr in ("common_base", "commonBase", "base", "uav_base", "uavBase", "launch_point", "launchPoint"):
        point = _lonlat_from_value(_attr_value(entity, attr))
        if point is not None:
            return point

    lon = _ngsi_value(uav_settings.get("base_lon"))
    if lon is None:
        lon = _ngsi_value(uav_settings.get("baseLon"))
    if lon is None:
        lon = _ngsi_value(uav_settings.get("launch_lon"))
    lat = _ngsi_value(uav_settings.get("base_lat"))
    if lat is None:
        lat = _ngsi_value(uav_settings.get("baseLat"))
    if lat is None:
        lat = _ngsi_value(uav_settings.get("launch_lat"))
    if lon is None:
        lon = _attr_value(entity, "base_lon")
    if lon is None:
        lon = _attr_value(entity, "baseLon")
    if lon is None:
        lon = _attr_value(entity, "launch_lon")
    if lat is None:
        lat = _attr_value(entity, "base_lat")
    if lat is None:
        lat = _attr_value(entity, "baseLat")
    if lat is None:
        lat = _attr_value(entity, "launch_lat")
    if lon is not None and lat is not None:
        return float(lon), float(lat)
    return None


def _bool_from_value(value) -> Optional[bool]:
    value = _ngsi_value(value)
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        text = value.strip().lower()
        if text in {"true", "1", "yes", "y", "on", "multi", "multi-uav", "multi_uav"}:
            return True
        if text in {"false", "0", "no", "n", "off", "single", "single-uav", "single_uav"}:
            return False
    return None


def _positive_int_from_value(value) -> Optional[int]:
    value = _ngsi_value(value)
    if value is None or value == "":
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def _positive_float_from_value(value) -> Optional[float]:
    value = _ngsi_value(value)
    if value is None or value == "":
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def extract_multi_uav_config(entity: dict) -> Tuple[bool, Optional[int]]:
    """Read Alert mission UAV config as (multi_uav_enabled, exact_uav_count)."""
    uav_settings = _uav_settings_value(entity)
    for attr in ("multi_uav", "multiUav", "multi_uav_enabled", "multiUavEnabled", "use_multi_uav", "useMultiUav"):
        value = _ngsi_value(uav_settings.get(attr))
        if isinstance(value, dict):
            enabled = _bool_from_value(value.get("enabled"))
            count = None
            for key in ("number_of_uavs", "numberOfUavs", "uav_count", "uavCount", "count"):
                count = _positive_int_from_value(value.get(key))
                if count is not None:
                    break
            if enabled is None:
                enabled = count is not None and count > 1
            return bool(enabled), count

        parsed = _bool_from_value(value)
        if parsed is not None:
            return parsed, None

    enabled = _bool_from_value(_ngsi_value(uav_settings.get("enabled")))
    count = None
    for attr in ("number_of_uavs", "numberOfUavs", "uav_count", "uavCount", "count"):
        count = _positive_int_from_value(_ngsi_value(uav_settings.get(attr)))
        if count is not None:
            break
    if enabled is not None or count is not None:
        if enabled is None:
            enabled = count is not None and count > 1
        return bool(enabled), count

    for attr in ("multi_uav", "multiUav", "multi_uav_enabled", "multiUavEnabled", "use_multi_uav", "useMultiUav"):
        value = _attr_value(entity, attr)
        if isinstance(value, dict):
            enabled = _bool_from_value(value.get("enabled"))
            count = None
            for key in ("number_of_uavs", "numberOfUavs", "uav_count", "uavCount", "count"):
                count = _positive_int_from_value(value.get(key))
                if count is not None:
                    break
            if enabled is None:
                enabled = count is not None and count > 1
            return bool(enabled), count

        parsed = _bool_from_value(value)
        if parsed is not None:
            return parsed, None

    for attr in ("uav_count", "uavCount", "number_of_uavs", "numberOfUavs"):
        count = _positive_int_from_value(_attr_value(entity, attr))
        if count is not None:
            return count > 1, count
    return False, None


def extract_sweep_m(entity: dict) -> Optional[float]:
    """Read optional fixed sweep distance in meters from an Alert."""
    uav_settings = _uav_settings_value(entity)
    for attr in ("sweep", "sweep_m", "sweepM", "sweep_distance_m", "sweepDistanceM", "sweep_distance"):
        value = _ngsi_value(uav_settings.get(attr))
        if isinstance(value, dict):
            mode = str(value.get("mode", "fixed")).strip().lower()
            if mode not in {"fixed", "manual"}:
                return None
            for key in ("distance_m", "distanceM", "sweep_m", "sweepM", "value", "meters", "m"):
                parsed = _positive_float_from_value(value.get(key))
                if parsed is not None:
                    return parsed
        else:
            parsed = _positive_float_from_value(value)
            if parsed is not None:
                return parsed

    for attr in ("sweep", "sweep_m", "sweepM", "sweep_distance_m", "sweepDistanceM", "sweep_distance"):
        value = _attr_value(entity, attr)
        if isinstance(value, dict):
            mode = str(value.get("mode", "fixed")).strip().lower()
            if mode not in {"fixed", "manual"}:
                return None
            for key in ("distance_m", "distanceM", "sweep_m", "sweepM", "value", "meters", "m"):
                parsed = _positive_float_from_value(value.get(key))
                if parsed is not None:
                    return parsed
        else:
            parsed = _positive_float_from_value(value)
            if parsed is not None:
                return parsed
    return None


def get_standalone_planner_params(entity_type: str,
                                  base_lon: Optional[float] = None,
                                  base_lat: Optional[float] = None,
                                  multi_uav: bool = False,
                                  uav_count: Optional[int] = None,
                                  sweep_m: Optional[float] = None):
    from generate_tema_outputs_local import RunParams

    hazard_mode = "none"
    hazard_name = "hazard"
    hazard_prob_thr = 0.6

    if entity_type == "Maps4Fire":
        hazard_mode = "avoid"
        hazard_name = "fire"
        hazard_prob_thr = 0.60
    elif entity_type == "Maps4Flood":
        hazard_mode = "none"
        hazard_name = "flood"

    is_fire = entity_type == "Maps4Fire"
    is_flood = entity_type == "Maps4Flood"

    return RunParams(
        res_m=5.0,
        p_floor=0.10,
        hazard_mode=hazard_mode,
        hazard_name=hazard_name,
        hazard_prob_thr=hazard_prob_thr,
        hazard_buffer_m=100.0 if is_fire else 0.0,
        survey_prob_min=0.35 if is_fire else (0.20 if is_flood else None),
        survey_prob_max=0.60 if is_fire else (0.90 if is_flood else None),
        smooth_sigma_m=15.0,
        sigma_floor_frac=0.10,
        sigma_quantile=0.30 if is_flood else 0.60,
        min_cells=50 if is_flood else 9,
        sweep_m=float(sweep_m) if sweep_m is not None else (70.0 if is_flood else 150.0),
        sample_step_m=10.0,
        max_route_m=30000.0 if multi_uav and uav_count is None else 0.0,
        forced_uav_count=uav_count if multi_uav else None,
        route_simplify_m=0.0,
        base_lon=base_lon,
        base_lat=base_lat,
        keep_largest_polygon=False,
        add_base_to_route=True,
    )


def plan_routes_with_standalone_method(src_tif: str,
                                       entity_type: str,
                                       base_lon: Optional[float] = None,
                                       base_lat: Optional[float] = None,
                                       multi_uav: bool = False,
                                       uav_count: Optional[int] = None,
                                       sweep_m: Optional[float] = None) -> dict[str, LineString]:
    from generate_tema_outputs_local import (
        read_src_array,
        reproject_to_3035,
        gaussian_smooth,
        bernoulli_entropy,
        build_planning_masks,
        mask_to_polygons,
        pick_planning_polygons,
        build_partitioned_routes,
    )

    params = get_standalone_planner_params(
        entity_type,
        base_lon=base_lon,
        base_lat=base_lat,
        multi_uav=multi_uav,
        uav_count=uav_count,
        sweep_m=sweep_m,
    )

    src_arr, src_transform, _, src_bounds = read_src_array(src_tif)
    raw3035, dst_transform, dst_bounds = reproject_to_3035(src_arr, src_transform, params.res_m, src_bounds)

    raw_max = float(np.max(raw3035)) if raw3035.size else 0.0
    if raw_max <= 0:
        return {}

    thr = float(params.p_floor * raw_max)
    th = raw3035.copy()
    th[th <= thr] = 0.0

    sm = gaussian_smooth(th, params.smooth_sigma_m, params.res_m)
    sigma = bernoulli_entropy(sm)
    sigma_max = float(np.max(sigma)) if sigma.size else 0.0

    if sigma_max <= 0:
        return {}

    if params.sigma_quantile is not None:
        q = max(0.0, min(1.0, float(params.sigma_quantile)))
        sigma_thr = float(np.quantile(sigma, q))
    else:
        sigma_thr = float(params.sigma_floor_frac * sigma_max)

    _, hazard_mask, survey_mask = build_planning_masks(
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
    traversal_mask = ~hazard_mask if params.hazard_mode == "avoid" else np.ones_like(survey_mask, dtype=bool)

    polys = mask_to_polygons(survey_mask, dst_transform, params.res_m, params.min_cells)
    plan_polys = pick_planning_polygons(polys, params.keep_largest_polygon)
    if not plan_polys:
        return {}

    if entity_type == "Maps4Flood":
        from rasterio.features import rasterize
        from shapely.ops import unary_union

        hull = unary_union(plan_polys).convex_hull
        if not isinstance(hull, Polygon) or hull.is_empty or hull.area <= 0:
            return {}

        survey_mask = rasterize(
            [(hull.__geo_interface__, 1)],
            out_shape=survey_mask.shape,
            transform=dst_transform,
            fill=0,
            dtype="uint8",
            all_touched=True,
        ).astype(bool)
        plan_polys = [hull]
        logger.info(
            "Using Maps4Flood convex-hull survey area: "
            f"{len(polys)} filtered polygon(s), hull area={hull.area:.1f} m²"
        )

    base_xy = None
    if params.base_lon is not None and params.base_lat is not None:
        from pyproj import Transformer
        from generate_tema_outputs_local import SRC_CRS, DST_CRS

        base_xy = Transformer.from_crs(SRC_CRS, DST_CRS, always_xy=True).transform(
            float(params.base_lon),
            float(params.base_lat),
        )

    return build_partitioned_routes(
        survey_mask,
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


def route_has_waypoints(route: LineString) -> bool:
    """A publishable route must contain at least one real segment."""
    if route is None or route.is_empty:
        return False
    try:
        coords = list(route.coords)
    except Exception:
        return False
    return len(coords) >= 2 and float(route.length) > 0.0


def filter_valid_routes(routes: dict[str, LineString]) -> dict[str, LineString]:
    return {uav_id: route for uav_id, route in routes.items() if route_has_waypoints(route)}


def geojson_has_waypoints(path: str) -> bool:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        logger.error(f"Cannot validate route GeoJSON {path}: {e}")
        return False

    for feature in data.get("features", []):
        geometry = feature.get("geometry") or {}
        if geometry.get("type") != "LineString":
            continue
        coords = geometry.get("coordinates") or []
        if len(coords) >= 2:
            return True
    return False


def update_entity(routes_local_filename: str, bm_id: str) -> bool:
    """Update our entity on the Context Broker with the GEOJSON file provided."""
    if not geojson_has_waypoints(routes_local_filename):
        logger.warning(
            f"Skipping MinIO upload and entity update for bm_id {bm_id}: "
            f"route GeoJSON has no valid waypoints."
        )
        return False

    max_retries = 3

    for attempt in range(max_retries):
        try:
            # timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
            timestamp = datetime.now().strftime("%Y-%m-%dT%H:%M:%SZ")
            timestamp = timestamp.replace(":", "-")
            object_name = f"pdm04/{bm_id}/route_{timestamp}.json"

            # Upload to MinIO
            minio_client.upload_file(config.BUCKET_NAME, object_name, routes_local_filename)

            # Load entity template and update
            entity_template_path = "data/tema_integration/entity_archetype.json"
            with open(entity_template_path) as f:
                d = json.load(f)
                if "id" in d:
                    del d["id"]
                if "type" in d:
                    del d["type"]
                d["time_stamp"]["value"] = timestamp
                d["filename"]["value"] = object_name
                d["bm_id"]["value"] = bm_id

            ngsi_ld_client.update_entity(d)
            logger.info(f"Successfully updated entity for bm_id: {bm_id}")
            return True

        except Exception as e:
            logger.error(f"Attempt {attempt + 1} failed to update entity: {e}")
            if attempt < max_retries - 1:
                time.sleep(2 * (attempt + 1))
            else:
                logger.error(f"Failed to update entity after {max_retries} attempts")
                raise


def create_entity():
    """Create the initial entity in Context Broker"""
    max_retries = 3
    for attempt in range(max_retries):
        try:
            entity_template_path = "data/tema_integration/entity_archetype.json"
            with open(entity_template_path) as f:
                timestamp = datetime.now().strftime("%Y-%m-%dT%H:%M:%SZ")
                timestamp = timestamp.replace(":", "-")
                d = json.load(f)
                d["time_stamp"]["value"] = timestamp

            ngsi_ld_client.create_entity(d)
            logger.info("Successfully created initial entity")
            return
        except Exception as e:
            logger.error(f"Attempt {attempt + 1} failed to create entity: {e}")
            if attempt < max_retries - 1:
                time.sleep(2 * (attempt + 1))
            else:
                logger.error("Failed to create initial entity after multiple attempts")
                raise


def process_occupancy_grid(bucket: str,
                           object_name: str,
                           bm_id: str,
                           entity_type: str,
                           base_lon: Optional[float] = None,
                           base_lat: Optional[float] = None,
                           multi_uav: bool = False,
                           uav_count: Optional[int] = None,
                           sweep_m: Optional[float] = None):
    """Process the occupancy grid and generate UAV routes."""
    # while True:
    try:
        app.state.set_status("computing")
        app.state.set_bm_id(bm_id)

        logger.info(f"Starting occupancy grid processing for bm_id: {bm_id}")

        # Check if object exists
        if not minio_client.stat_object(bucket, object_name):
            logger.error(f"Occupancy grid not found: {object_name} in bucket {bucket}")
            app.state.set_status("error")
            return
        # Download file
        download_dir = tempfile.mkdtemp(prefix="minio_downloads")
        downloaded_file_path = minio_client.download_file(bucket, object_name, os.path.join(download_dir, object_name))
        logger.info(f"Downloaded occupancy grid to: {downloaded_file_path}")
        # Process the occupancy grid
        if base_lon is not None and base_lat is not None:
            logger.info(f"Using common UAV base for {bm_id}: lon={base_lon}, lat={base_lat}")
        else:
            logger.info(f"No common UAV base provided for {bm_id}; planner will choose per-partition bases.")

        logger.info(
            f"Multi-UAV planning for {bm_id}: "
            f"{'enabled' if multi_uav else 'disabled'}"
            f"{f' (forced count={uav_count})' if multi_uav and uav_count is not None else ''}"
        )
        logger.info(f"Sweep distance for {bm_id}: {sweep_m if sweep_m is not None else 'default'} m")

        routes = plan_routes_with_standalone_method(
            downloaded_file_path,
            entity_type,
            base_lon=base_lon,
            base_lat=base_lat,
            multi_uav=multi_uav,
            uav_count=uav_count,
            sweep_m=sweep_m,
        )
        valid_routes = filter_valid_routes(routes)
        if not valid_routes:
            logger.warning(
                f"No valid trajectories generated for bm_id {bm_id}; "
                "skipping MinIO upload and entity update."
            )
            app.state.set_status("inactive")
            return
        if len(valid_routes) != len(routes):
            logger.warning(
                f"Dropped {len(routes) - len(valid_routes)} invalid route(s) for bm_id {bm_id} "
                "before publishing."
            )

        routes_local_filename = os.path.join(download_dir, f"og_routes_{bm_id}.json")
        dump_collection_to_geojson(routes_local_filename, routes_to_collection(valid_routes))

        # Update entity only after the route file has been validated.
        if not update_entity(routes_local_filename, bm_id):
            app.state.set_status("inactive")
            return
        app.state.set_status("inactive")
        logger.info(f"Successfully completed occupancy grid processing for bm_id: {bm_id}")
        # time.sleep(300)
    except Exception as e:
        logger.error(f"Occupancy grid processing failed for bm_id {bm_id}: {e}")
        app.state.set_status("error")
    finally:
        # Cleanup temporary files
        try:
            if 'download_dir' in locals():
                shutil.rmtree(download_dir, ignore_errors=True)
        except Exception as cleanup_error:
            logger.warning(f"Cleanup error: {cleanup_error}")


def process_roi(polygon: Polygon, bm_id: str):
    """Process ROI polygon and generate coverage path."""
    try:
        app.state.set_status("computing")
        app.state.set_bm_id(bm_id)

        logger.info(f"Starting ROI processing for bm_id: {bm_id}")

        ref_point = Point(polygon.exterior.coords[0])
        l = polygon.length / 4
        route_coords = get_parts(plan_route(polygon, ref_point, ref_point, sweeping_width=max(int(l / 20), 30)))[
            0].coords
        routes = {}
        routes["UAV_0"] = LineString(route_coords)

        dump_collection_to_geojson("./data/tema_integration/roi_routes.json", routes_to_collection(routes))
        update_entity("data/tema_integration/roi_routes.json", bm_id)

        app.state.set_status("inactive")
        logger.info(f"Successfully completed ROI processing for bm_id: {bm_id}")

    except Exception as e:
        logger.error(f"ROI processing failed for bm_id {bm_id}: {e}")
        app.state.set_status("error")


def process_multiroi(polygons: list, bm_id: str):
    """Process multiple ROI polygons."""
    try:
        app.state.set_status("computing")
        app.state.set_bm_id(bm_id)

        logger.info(f"Starting Multi-ROI processing for bm_id: {bm_id}")

        route_coords = []
        l = polygons[0].length / 4
        init_p = Point(polygons[0].exterior.coords[0])
        end_p = Point(polygons[1].centroid.coords)
        route_coords.extend(
            map(lambda tuple: Point(tuple),
                get_parts(plan_route(polygons[0], init_p, end_p, sweeping_width=max(int(l / 20), 30)))[0].coords)
        )
        route_coords = route_coords[:-1]  # Remove last point to avoid duplicates

        for k, polygon in enumerate(polygons[1:-1]):
            l = polygon.length / 4
            init_p = Point(route_coords[-1])
            end_p = Point(polygons[k + 1].centroid.coords)
            route_coords.extend(
                map(lambda tuple: Point(tuple),
                    get_parts(plan_route(polygon, init_p, end_p, sweeping_width=max(int(l / 20), 30)))[0].coords)
            )
            route_coords = route_coords[:-1]

        init_p = Point(route_coords[-1])
        end_p = Point(polygons[0].exterior.coords[0])
        l = polygons[0].length / 4
        route_coords.extend(
            map(lambda tuple: Point(tuple),
                get_parts(plan_route(polygons[-1], init_p, end_p, sweeping_width=max(int(l / 20), 30)))[0].coords)
        )

        routes = {"UAV_0": LineString(route_coords)}

        dump_collection_to_geojson("./data/tema_integration/roi_routes.json", routes_to_collection(routes))
        update_entity("data/tema_integration/roi_routes.json", bm_id)

        app.state.set_status("inactive")
        logger.info(f"Successfully completed Multi-ROI processing for bm_id: {bm_id}")

    except Exception as e:
        logger.error(f"Multi-ROI processing failed for bm_id {bm_id}: {e}")
        app.state.set_status("error")


def health_check():
    """Background health check for external services"""
    while app.running:
        try:
            # Check MinIO - use list_objects which we know works
            minio_health = False
            try:
                objects = minio_client.list_objects(config.BUCKET_NAME, prefix='')
                minio_health = True
                logger.debug(f"MinIO health check passed - {len(objects) if objects else 0} objects in bucket")
            except Exception as e:
                logger.warning(f"MinIO health check issue: {e}")
                minio_health = False

            # Check Context Broker
            broker_health = False
            try:
                broker_health = ngsi_ld_client.check_entity_exists(config.ENTITY_ID)
                logger.debug("Context Broker health check passed")
            except Exception as e:
                logger.warning(f"Context Broker health check issue: {e}")
                broker_health = False

            # Update app status if services are down
            if not minio_health or not broker_health:
                app.state.set_status("error")
            elif app.state.get_status() == "error":
                app.state.set_status("inactive")

        except Exception as e:
            logger.error(f"Health check error: {e}")

        time.sleep(60)  # Check every minute

def subscription_refresh():
    """Background thread to refresh subscriptions periodically"""
    while app.running:
        try:
            register_subscription_once()
            time.sleep(3600)  # Refresh every hour
        except Exception as e:
            logger.error(f"Subscription refresh error: {e}")
            time.sleep(300)  # Retry after 5 minutes on error


def register_subscription_once():
    """Register or update subscription"""
    max_retries = 3
    for attempt in range(max_retries):
        try:
            ngsi_ld_client.create_or_update_subscription(
                config.SUBSCRIPTION_ID, ["Maps4Fire", "Maps4Flood", "Alert"], notify_endpoint_url
            )
            logger.info(f"Subscription configured to notify: {notify_endpoint_url}")
            return
        except Exception as e:
            print(f"❌ Subscription registration attempt {attempt + 1} failed: {e}")
            logger.error(f"Subscription registration attempt {attempt + 1} failed: {e}")
            if attempt < max_retries - 1:
                time.sleep(5 * (attempt + 1))
            else:
                print("💥 Subscription registration failed after multiple attempts")
                logger.error("Subscription registration failed after multiple attempts")


def ts_from_filename(path: str):
    m = _TS_RE.search(path or "")
    if not m:
        return None
    return datetime.strptime(f"{m.group(1)}_{m.group(2)}", "%Y%m%d_%H%M%S").replace(tzinfo=timezone.utc)


def find_latest_map_for_bm_id(bm_id: str):
    """Find the latest eligible OGM map entity for this bm_id."""
    candidates = []
    for entity_type, limit in (("Maps4Flood", 200), ("Maps4Fire", 100)):
        for entity in ngsi_ld_client.get_entities_by_type(
                entity_type,
                limit=limit,
                attrs="filename,bucket,bm_id,creationDate",
        ):
            if entity.get("bm_id", {}).get("value") != bm_id:
                continue
            bucket = entity.get("bucket", {}).get("value")
            filename = entity.get("filename", {}).get("value")
            if not (bucket == "use" and filename and filename.startswith("pdm05/")):
                continue
            ts = ts_from_filename(filename)
            if not ts:
                logger.warning(f"Skipping {filename}: cannot parse timestamp")
                continue
            candidates.append((ts, entity_type, bucket, filename))

    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0], reverse=True)
    _, entity_type, bucket, filename = candidates[0]
    return bucket, filename, bm_id, entity_type


def bootstrap_latest_entity():
    """Initialize with the latest available entity from bucket: use, folder: pdm05"""
    # while True:
    max_retries = 3
    for attempt in range(max_retries):
        try:
            entities = []

            print("=== DEBUG: Fetching entities from Context Broker ===")

            # Get all Maps4Flood entities and inspect them
            maps4flood_entities = list(ngsi_ld_client.get_entities_by_type("Maps4Flood"))
            print(f"Found {len(maps4flood_entities)} Maps4Flood entities total")

            # Get all Maps4Fire entities and inspect them
            maps4fire_entities = list(ngsi_ld_client.get_entities_by_type("Maps4Fire"))
            print(f"Found {len(maps4fire_entities)} Maps4Fire entities total")

            # Get all Alert entities
            alert_entities = list(ngsi_ld_client.get_entities_by_type("Alert"))
            print(f"Found {len(alert_entities)} Alert entities total")

            # Process Maps4Flood and Maps4Fire entities
            # for entity in chain(maps4flood_entities, maps4fire_entities):
            for entity in chain(
                    ngsi_ld_client.get_entities_by_type("Maps4Flood", limit=200,
                                                        attrs="filename,bucket,bm_id,creationDate"),
                    ngsi_ld_client.get_entities_by_type("Maps4Fire", limit=100,
                                                        attrs="filename,bucket,bm_id,creationDate"),
            ):
                bucket = entity.get('bucket', {}).get('value')
                filename = entity.get('filename', {}).get('value')

                # Keep only use/pdm05 files
                if not (bucket == "use" and filename and filename.startswith("pdm05/")):
                    continue  # skip
                ts = ts_from_filename(filename)
                if not ts:
                    logger.warning(f"Skipping {filename}: cannot parse timestamp")
                    continue

                entities.append({'timestamp': ts, 'entity': entity, 'source': 'filename'})

            # Process Alert entities (keep these without bucket/filtering)
            for entity in alert_entities:
                # entity_id = entity.get('id', 'N/A')
                sent_time = entity.get('sent', {}).get('value', 'N/A')

                # print(f"Alert Entity: {entity_id}")
                # print(f"  Sent: {sent_time}")

                try:
                    dt = datetime.fromisoformat(sent_time.replace('Z', '+00:00'))
                except ValueError:
                    try:
                        dt = datetime.strptime(sent_time, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)
                    except Exception as e:
                        print(f"  ❌ Failed to parse sent time: {e}")
                        continue

                if dt.tzinfo is None:
                    print(f"  ❌ No timezone info, ignoring")
                else:
                    alert_bm_id = entity.get("bm_id", {}).get("value")
                    common_base = extract_common_base(entity)
                    if alert_bm_id and common_base:
                        app.state.set_common_base(alert_bm_id, common_base[0], common_base[1])
                        logger.info(
                            f"Cached Alert common base for bm_id {alert_bm_id}: "
                            f"lon={common_base[0]}, lat={common_base[1]}"
                        )
                    if alert_bm_id:
                        multi_uav, uav_count = extract_multi_uav_config(entity)
                        app.state.set_multi_uav(alert_bm_id, multi_uav)
                        app.state.set_uav_count(alert_bm_id, uav_count if multi_uav else None)
                        sweep_m = extract_sweep_m(entity)
                        app.state.set_sweep_m(alert_bm_id, sweep_m)
                        logger.info(
                            f"Cached Alert multi-UAV config for bm_id {alert_bm_id}: "
                            f"enabled={multi_uav}, uav_count={uav_count}"
                        )
                        logger.info(f"Cached Alert sweep for bm_id {alert_bm_id}: {sweep_m}")
                    entities.append({'timestamp': dt, 'entity': entity, 'source': 'alert_sent'})
                    # print(f"  ✅ ADDED: {dt}")

            # print(f"=== FINAL: Found {len(entities)} eligible entities ===")

            # Log all found entities for debugging
            # for i, entity in enumerate(entities):
            #     filename = entity['entity'].get('filename', {}).get('value', 'N/A')
            #     timestamp = entity['timestamp']
            #     source = entity.get('source', 'unknown')
            #     entity_id = entity['entity'].get('id', 'N/A')
            #     print(f"{i + 1}. Entity: {entity_id}")
            #     print(f"   Filename: {filename}")
            #     print(f"   Timestamp: {timestamp}")
            #     print(f"   Source: {source}")

            if len(entities) > 0:
                entities.sort(key=lambda x: x['timestamp'], reverse=True)
                latest_entity = entities[0]

                print("=== SELECTED LATEST ENTITY ===")
                latest_filename = latest_entity['entity'].get('filename', {}).get('value', 'N/A')
                latest_timestamp = latest_entity['timestamp']
                latest_source = latest_entity.get('source', 'unknown')
                latest_entity_id = latest_entity['entity'].get('id', 'N/A')
                print(f"Entity ID: {latest_entity_id}")
                print(f"Filename: {latest_filename}")
                print(f"Timestamp: {latest_timestamp}")
                print(f"Source: {latest_source}")
                print("==============================")

                latest_entity_type = latest_entity['entity']['type']
                bm_id = latest_entity['entity'].get("bm_id", {}).get('value')

                if not bm_id:
                    logger.warning("No bm_id found in latest entity, skipping bootstrap processing")
                    return

                app.state.set_bm_id(bm_id)
                print(
                    f"🚀 Processing latest entity from {latest_entity['timestamp']} (type: {latest_entity_type}), bm_id: {bm_id}")

                if latest_entity_type == "Alert":
                    common_base = app.state.get_common_base(bm_id)
                    multi_uav = app.state.get_multi_uav(bm_id)
                    uav_count = app.state.get_uav_count(bm_id) if multi_uav else None
                    sweep_m = app.state.get_sweep_m(bm_id)
                    latest_map = find_latest_map_for_bm_id(bm_id)
                    if latest_map is not None:
                        bucket, filename, _, map_entity_type = latest_map
                        logger.info(
                            f"Latest entity is Alert; processing latest {map_entity_type} map "
                            f"for bm_id {bm_id}: {filename}"
                        )
                        process_occupancy_grid(
                            bucket,
                            filename,
                            bm_id,
                            map_entity_type,
                            base_lon=common_base[0] if common_base else None,
                            base_lat=common_base[1] if common_base else None,
                            multi_uav=multi_uav,
                            uav_count=uav_count,
                            sweep_m=sweep_m,
                        )
                        return

                    area_value = latest_entity['entity'].get('area', {}).get('value', {})
                    if not area_value:
                        logger.warning("Alert entity missing area information")
                        return

                    if area_value.get('type') == 'Polygon':
                        coords = latest_entity['entity']['location']['value']['coordinates'][0]
                        logger.debug(f"Single Polygon with Coords: {coords}")
                        process_roi(Polygon(coords), bm_id)

                    elif area_value.get('type') == 'MultiPolygon':
                        polygons = []
                        for area in latest_entity['entity']['location']['value']['coordinates']:
                            coords = area[0]
                            coords = latlong2EU(np.flip(np.array(coords), axis=1))
                            poly = Polygon(coords)
                            polygons.append(poly)

                        process_multiroi(polygons, bm_id)
                    else:
                        logger.warning(f"Alert does not contain a valid area type: {area_value.get('type')}")

                elif latest_entity_type in ["Maps4Flood", "Maps4Fire"]:
                    bucket = latest_entity['entity'].get('bucket', {}).get('value')
                    filename = latest_entity['entity'].get('filename', {}).get('value')
                    common_base = app.state.get_common_base(bm_id)
                    multi_uav = app.state.get_multi_uav(bm_id)
                    uav_count = app.state.get_uav_count(bm_id) if multi_uav else None
                    sweep_m = app.state.get_sweep_m(bm_id)
                    if bucket and filename:
                        logger.info(f" Processing occupancy grid for {latest_entity_type}")
                        logger.info(f" Bucket: {bucket}, Filename: {filename}, BM_ID: {bm_id}")
                        process_occupancy_grid(
                            bucket,
                            filename,
                            bm_id,
                            latest_entity_type,
                            base_lon=common_base[0] if common_base else None,
                            base_lat=common_base[1] if common_base else None,
                            multi_uav=multi_uav,
                            uav_count=uav_count,
                            sweep_m=sweep_m,
                        )
                    else:
                        logger.warning(f"{latest_entity_type} entity missing bucket or filename")
            else:
                logger.info("No entities found for bootstrap processing (after filtering for use/pdm05)")

            break

        except Exception as e:
            logger.error(f"Bootstrap attempt {attempt + 1} failed: {e}")
            import traceback
            traceback.print_exc()
            if attempt < max_retries - 1:
                time.sleep(5 * (attempt + 1))
            else:
                logger.error("Bootstrap failed after multiple attempts")

# Initialize services
config.ENTITY_ID = config.ENTITY_ID
ngsi_ld_client = NGSILDClient(config.BROKER_URL, config.ENTITY_ID)
minio_client = MinIOClient(config.MINIO_ENDPOINT, config.MINIO_ACCESS_KEY, config.MINIO_SECRET_KEY)

# Application routes
if config.APPLICATION_ROOT != "":
    app.config['APPLICATION_ROOT'] = application_root


@app.route(status_address, methods=['GET'])
def status():
    """Enhanced status endpoint"""
    status_info = {
        "status": app.state.get_status(),
        "last_notification": app.state.get_last_notification(),
        "current_bm_id": app.state.get_bm_id(),
        "bucket_name": config.BUCKET_NAME,
        "entity_id": config.ENTITY_ID,
        "timestamp": datetime.now().isoformat(),
        "note": "Application is ready to process notifications"
    }
    return jsonify(status_info), 200


# @app.route(notification_endpoint + "/", methods=['POST'])
@app.route(config.APPLICATION_ROOT+f'/{config.NOTIFY_ENDPOINT}/', methods=['POST'])
def notify():
    try:
        notifications = request.json.get("data", [])
        for i, notification in enumerate(notifications):
            print(f"Notification {i + 1}:")
            print(f"  Type: {notification.get('type')}")
            print(f"  ID: {notification.get('id')}")
            bm_id = notification.get("bm_id", {}).get("value")
            print(f"  BM_ID: {bm_id}")

        for n in notifications:
            if not isinstance(n, dict):
                logger.error(f"Invalid notification: Expected a dictionary, got {type(n)}.", exc_info=True)
                print("Invalid notification: Expected a dictionary, got {type(n)}.")
                return jsonify({"error": f"Invalid notification format: {n}"}), 400
            else:
                logger.info(f"Received notification batch with {len(notifications)} items")
                print(f"Received notification batch with {len(notifications)} items")

        filtered_notifications = []
        alert_bm_ids = set()
        for notification in notifications:
            if notification.get("type") != "Alert":
                continue

            bm_id = notification.get("bm_id", {}).get("value")
            if bm_id:
                alert_bm_ids.add(bm_id)
            common_base = extract_common_base(notification)
            if bm_id and common_base:
                app.state.set_common_base(bm_id, common_base[0], common_base[1])
                logger.info(
                    f"Cached Alert common base for bm_id {bm_id}: "
                    f"lon={common_base[0]}, lat={common_base[1]}"
                )
            if bm_id:
                multi_uav, uav_count = extract_multi_uav_config(notification)
                app.state.set_multi_uav(bm_id, multi_uav)
                app.state.set_uav_count(bm_id, uav_count if multi_uav else None)
                sweep_m = extract_sweep_m(notification)
                app.state.set_sweep_m(bm_id, sweep_m)
                logger.info(
                    f"Cached Alert multi-UAV config for bm_id {bm_id}: "
                    f"enabled={multi_uav}, uav_count={uav_count}"
                )
                logger.info(f"Cached Alert sweep for bm_id {bm_id}: {sweep_m}")

        for notification in notifications:
            app.state.set_last_notification(notification)

            bucket = notification.get("bucket", {}).get("value")
            object_name = notification.get("filename", {}).get("value")
            bm_id = notification.get("bm_id", {}).get("value")
            entity_type = notification.get("type")

            if entity_type == "Alert":
                continue

            common_base = app.state.get_common_base(bm_id) if bm_id else None
            multi_uav = app.state.get_multi_uav(bm_id) if bm_id else False
            uav_count = app.state.get_uav_count(bm_id) if bm_id and multi_uav else None
            sweep_m = app.state.get_sweep_m(bm_id) if bm_id else None

            # Filter for use/pdm05
            if bucket == "use" and object_name and object_name.startswith("pdm05/"):
                if not all([bucket, object_name, bm_id]):
                    logger.error(f"Missing required fields in {entity_type} notification")
                    continue

                filtered_notifications.append((bucket, object_name, bm_id, entity_type, common_base, multi_uav, uav_count, sweep_m))
                logger.info(f"Processing notification for {entity_type}, bm_id: {bm_id}, file: {object_name}")
            else:
                logger.info(f"Skipping notification - not in use/pdm05: bucket={bucket}, filename={object_name}")

        queued_map_bm_ids = set()
        processing_count = 0

        # Process filtered notifications
        for bucket, object_name, bm_id, entity_type, common_base, multi_uav, uav_count, sweep_m in filtered_notifications:
            queued_map_bm_ids.add(bm_id)
            processing_count += 1
            future = app.executor.submit(
                process_occupancy_grid,
                bucket,
                object_name,
                bm_id,
                entity_type,
                common_base[0] if common_base else None,
                common_base[1] if common_base else None,
                multi_uav,
                uav_count,
                sweep_m,
            )
            future.add_done_callback(
                lambda f, b=bm_id: logger.info(f"Completed processing for bm_id: {b}")
            )

        for bm_id in alert_bm_ids - queued_map_bm_ids:
            latest_map = find_latest_map_for_bm_id(bm_id)
            if latest_map is None:
                logger.info(f"No eligible OGM map found yet for Alert bm_id {bm_id}; cached UAV settings only.")
                continue

            bucket, object_name, _, entity_type = latest_map
            common_base = app.state.get_common_base(bm_id)
            multi_uav = app.state.get_multi_uav(bm_id)
            uav_count = app.state.get_uav_count(bm_id) if multi_uav else None
            sweep_m = app.state.get_sweep_m(bm_id)
            logger.info(
                f"Alert updated UAV settings for bm_id {bm_id}; recomputing latest {entity_type} map: {object_name}"
            )
            processing_count += 1
            future = app.executor.submit(
                process_occupancy_grid,
                bucket,
                object_name,
                bm_id,
                entity_type,
                common_base[0] if common_base else None,
                common_base[1] if common_base else None,
                multi_uav,
                uav_count,
                sweep_m,
            )
            future.add_done_callback(
                lambda f, b=bm_id: logger.info(f"Completed Alert-triggered processing for bm_id: {b}")
            )

        return jsonify({"response": "received", "processing": processing_count}), 200

    except Exception as e:
        logger.error(f"Notification handling failed: {e}")
        return jsonify({"error": "Internal server error"}), 500

@app.route(application_root + '/health', methods=['GET'])
def health():
    """Health check endpoint with corrected MinIO checking"""
    try:
        # Check MinIO - use the same method as debug endpoint
        minio_health = False
        minio_error = None
        minio_details = {}

        try:
            # Use the same reliable method as the debug endpoint
            objects = minio_client.list_objects(config.BUCKET_NAME, prefix='')
            minio_health = True
            minio_details = {
                "method": "list_objects",
                "object_count": len(objects) if objects else 0,
                "sample_objects": objects[:3] if objects else []  # First 3 objects as sample
            }
        except Exception as e:
            minio_error = str(e)
            logger.warning(f"MinIO health check failed: {e}")

        # Check Context Broker
        broker_health = False
        broker_error = None
        try:
            broker_health = ngsi_ld_client.check_entity_exists(config.ENTITY_ID)
        except Exception as e:
            broker_error = str(e)
            logger.warning(f"Context Broker health check failed: {e}")

        # Determine overall health - both services should be healthy
        overall_health = minio_health and broker_health

        health_status = {
            "status": "healthy" if overall_health else "unhealthy",
            "timestamp": datetime.now().isoformat(),
            "services": {
                "minio": {
                    "status": "healthy" if minio_health else "unhealthy",
                    "error": minio_error if not minio_health else None,
                    "details": minio_details if minio_health else None
                },
                "context_broker": {
                    "status": "healthy" if broker_health else "unhealthy",
                    "error": broker_error if not broker_health else None
                }
            },
            "app_status": app.state.get_status(),
            "current_bm_id": app.state.get_bm_id()
        }

        status_code = 200 if overall_health else 503
        return jsonify(health_status), status_code

    except Exception as e:
        logger.error(f"Health check failed: {e}")
        return jsonify({
            "status": "unhealthy",
            "error": str(e),
            "timestamp": datetime.now().isoformat()
        }), 503

@app.route(application_root + '/debug/minio', methods=['GET'])
def debug_minio():
    """Debug endpoint for MinIO connection issues"""
    try:
        diagnostics = {
            "minio_endpoint": config.MINIO_ENDPOINT,
            "bucket_name": config.BUCKET_NAME,
            "access_key_set": bool(config.MINIO_ACCESS_KEY and config.MINIO_ACCESS_KEY.strip()),
            "secret_key_set": bool(config.MINIO_SECRET_KEY and config.MINIO_SECRET_KEY.strip()),
            "access_key_length": len(config.MINIO_ACCESS_KEY) if config.MINIO_ACCESS_KEY else 0,
            "secret_key_length": len(config.MINIO_SECRET_KEY) if config.MINIO_SECRET_KEY else 0,
            "timestamp": datetime.now().isoformat()
        }

        # Test 1: Basic connectivity
        try:
            # Try to list objects in the bucket
            objects = minio_client.list_objects(config.BUCKET_NAME, prefix='')
            diagnostics["list_objects_test"] = "success"
            diagnostics["objects_count"] = len(objects) if objects else 0
            diagnostics["sample_objects"] = objects[-100:] if objects else []  # First 5 objects
        except Exception as e:
            diagnostics["list_objects_test"] = f"failed: {str(e)}"

        # Test 2: Upload a test file
        try:
            test_content = f"MinIO debug test at {datetime.now().isoformat()}"
            with tempfile.NamedTemporaryFile(mode='w', delete=False) as f:
                f.write(test_content)
                temp_file = f.name

            test_object_name = f"debug_test_{int(time.time())}.txt"
            minio_client.upload_file(config.BUCKET_NAME, test_object_name, temp_file)
            diagnostics["upload_test"] = "success"
            diagnostics["test_object"] = test_object_name

            # Clean up
            os.unlink(temp_file)
        except Exception as e:
            diagnostics["upload_test"] = f"failed: {str(e)}"

        # Test 3: Download test (if upload was successful)
        if diagnostics.get("upload_test") == "success":
            try:
                download_path = tempfile.mktemp(prefix="minio_download_")
                minio_client.download_file(config.BUCKET_NAME, diagnostics["test_object"], download_path)

                with open(download_path, 'r') as f:
                    content = f.read()
                diagnostics["download_test"] = "success"
                diagnostics["downloaded_content"] = content[:100]  # First 100 chars

                # Clean up
                os.unlink(download_path)
            except Exception as e:
                diagnostics["download_test"] = f"failed: {str(e)}"

        return jsonify(diagnostics), 200

    except Exception as e:
        return jsonify({"error": str(e)}), 500

# Application initialization
def initialize_application():
    """Initialize the application with all required setup"""
    # while True:
    try:
        # Create entity if missing
        if not ngsi_ld_client.check_entity_exists(config.ENTITY_ID):
            logger.info("Entity missing from context broker, creating it.")
            create_entity()
        # Bootstrap with latest entity
        bootstrap_latest_entity()
        print(f'Entity updated at time {datetime.now().isoformat(timespec="seconds").replace("+00:00", "Z")}')
        print('******************************************************')
        register_subscription_once()
        # Start background threads
        app.health_check_thread = threading.Thread(target=health_check, daemon=True, name="health_check")
        app.health_check_thread.start()
        app.subscription_refresh_thread = threading.Thread(target=subscription_refresh, daemon=True,
                                                           name="subscription_refresh")
        app.subscription_refresh_thread.start()
        logger.info("Application initialized successfully")
        # time.sleep(300)
    
    except Exception as e:
        logger.error(f"Application initialization failed: {e}")
        app.state.set_status("error")


def run_app():
    """Initialize and return the app for running"""
    initialize_application()
    return app
