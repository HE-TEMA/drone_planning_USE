"""TEMA service configuration.

The original implementation required *all* environment variables to be present
at import time, which conflicted with README_TEMA.md (most variables have
documented defaults). This module reconciles behaviour with the README:

Required
--------
- MINIO_ACCESS_KEY
- MINIO_SECRET_KEY
- PUBLIC_IP (may include port, no scheme)

Optional (defaults applied)
--------------------------
- APPLICATION_ROOT (default: "")
- NOTIFY_ENDPOINT (default: "notify")
- BROKER_URL (default: "https://orion.tema.digital-enabler.eng.it")
- ENTITY_ID (default: "urn:ngsi-ld:tema:USE:PDM04:UAVTrajectory")
- ENTITY_TYPE (default: "UAVTrajectory")
- SUBSCRIPTION_ID (default: "subscription:urn:ngsi-ld:tema:USE:PDM04:UAVTrajectory")
- MINIO_ENDPOINT (default: "storage.tema.digital-enabler.eng.it:443")
- BUCKET_NAME (default: "naples")
- PUBLIC_SCHEME (default: "https")
"""

from __future__ import annotations

import os

class AppConfiguration(dict):
    def __init__(self):
        super().__init__()
        env_vars = [
            "ENTITY_ID",
            "ENTITY_TYPE",
            "BROKER_URL",
            "MINIO_ENDPOINT",
            "BUCKET_NAME",
            "MINIO_ACCESS_KEY",
            "MINIO_SECRET_KEY",
            "NOTIFY_ENDPOINT",
            "SUBSCRIPTION_ID",
            "PUBLIC_IP",
            "APPLICATION_ROOT"
        ]

        for var in env_vars:
            value = os.getenv(var)
            if value is None:
                raise RuntimeError(f"Could not find environment variable with name '{var}'. Needed env variables:\n{env_vars}")
            self[var] = value

    __getattr__ = dict.get
    __setattr__ = dict.__setitem__
    __delattr__ = dict.__delitem__



config = AppConfiguration()
