# PDM-tech-04: Drone Planning

PDM-tech-04 is the TEMA drone-planning service. It receives Orion/NGSI-LD
notifications for Alerts and Maps4Fire/Maps4Flood products, downloads the
referenced occupancy-grid map from MinIO, generates UAV survey trajectories,
uploads valid GeoJSON routes to MinIO, and updates the UAVTrajectory entity in
the Context Broker.

The service is implemented as a Flask application and is packaged with
`Dockerfile_TEMA`.

## Runtime workflow

1. The service starts and verifies or creates its UAVTrajectory entity and NGSI-LD subscription.
2. An Alert notification is used to cache the mission configuration for its `bm_id`.
3. A Maps4Fire or Maps4Flood notification identifies the MinIO bucket, object name, and `bm_id` of the OGM.
4. The service downloads the OGM, computes the survey mask, and generates one or more routes.
5. Empty or invalid routes are discarded. Valid routes are serialized as GeoJSON `LineString` features.
6. The valid route file is uploaded to MinIO and the UAVTrajectory entity is updated with its object name and timestamp.

For Maps4Flood, the current planner uses probability limits `0.20 <= p < 0.90`,
the 30th uncertainty quantile, and a minimum region size of 50 cells. The
selected regions are unified with a convex hull before lawnmower route
generation, which provides a continuous survey area and cleaner parallel
coverage lines. The fallback sweep distance is 70 m; an Alert-provided
`uav.value.sweep_m` overrides it. Maps4Fire retains hazard avoidance and its
fire-specific parameters.

## Alert UAV configuration

The planner reads the following optional `uav` property from an Alert:

```json
{
  "uav": {
    "type": "Property",
    "value": {
      "common_base": {
        "type": "Point",
        "coordinates": ["<longitude>", "<latitude>"]
      },
      "multi_uav": {
        "enabled": "<boolean>",
        "number_of_uavs": "<positive integer or null>"
      },
      "sweep_m": "<number>"
    }
  }
}
```

`enabled: false` produces one UAV route. With `enabled: true`, a positive
`number_of_uavs` requests that exact number; when it is omitted or null, the
planner estimates the required count using its route-length budget. The common
base is used as the start and return point for all generated routes.

## Build

From the repository root:

```bash
docker build -f Dockerfile_TEMA -t drone-planning-use:latest .
```

The image builds the EnergyAwareMCPP dependency and installs the pinned Python
dependencies from `requirements.txt`.

## Run

MinIO credentials and the public notification address are required at runtime.
Do not commit them to the repository.

```bash
docker run --rm -p 8080:8080 \
  -e MINIO_ACCESS_KEY='<minio-access-key>' \
  -e MINIO_SECRET_KEY='<minio-secret-key>' \
  -e PUBLIC_IP='<public-host-or-ip:port>' \
  -e APPLICATION_ROOT='pdm04' \
  -e NOTIFY_ENDPOINT='notify' \
  -e BROKER_URL='https://orion.tema.digital-enabler.eng.it' \
  -e MINIO_ENDPOINT='storage.tema.digital-enabler.eng.it:443' \
  -e BUCKET_NAME='use' \
  -e ENTITY_ID='urn:ngsi-ld:tema:USE:PDM04:UAVTrajectory:05' \
  -e ENTITY_TYPE='UAVTrajectory' \
  -e SUBSCRIPTION_ID='subscription:urn:ngsi-ld:tema:USE:PDM04:UAVTrajectory:dmalian_trial' \
  drone-planning-use:latest
```

The notification endpoint is:

```text
https://<PUBLIC_IP>/pdm04/notify/
```

Useful endpoints are `/health`, `/status/`, and `/debug/minio`. The debug
endpoint should be protected or disabled in production because it performs
MinIO diagnostics.

## Repository layout

```text
Dockerfile_TEMA                 Container build definition
requirements.txt                Pinned Python dependencies
tema.py                         Application entrypoint
tema/                           Flask service, configuration, MinIO, NGSI-LD
modules/                        Planning and geometry implementation
generate_tema_outputs_local.py  Shared OGM and route-generation algorithms
data/tema_integration/          UAVTrajectory entity template
```

Development experiments, generated route outputs, OGMs, archives, local
configuration files, caches, and Python build artifacts are intentionally
excluded by `.gitignore`.

## Limitations

The service generates and publishes route proposals. It does not directly fly
the UAVs, execute autopilot missions, or guarantee obstacle avoidance beyond
the planner's map and hazard-mask constraints. Operational deployment must
validate route length, battery, airspace, geofence, obstacle, and payload
constraints for the selected UAV and camera.
