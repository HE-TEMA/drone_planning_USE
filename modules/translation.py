# In this file, we define some auxiliary functions to convert between the GeoJSON format
# and the one used by Alvaro's GCS.

import json
import numpy as np
import os

def translate_to_GCS(geojson_path: str):
    """
    Translates a GeoJSON file to the GCS format used by Alvaro's code.
    It creates a new file with the translated data with the same name
    as the original but with "_GCS" as an appendix.
    
    Parameters:
    geojson_path (str): Path to the GeoJSON file.
    """
    
    f = open(geojson_path, "r")
    data = json.load(f)
    f.close()


    new_data = {
        "version": 3,
        "frame_id": "/gps",
        "desciption": "Generated using FireFlies. Translated to the GCS format."
    }

    routes = []

 
    for uav_route in data["features"]:

        coordinates = np.flip(np.array(uav_route["geometry"]["coordinates"]), axis = 1)

        wp_list = []

        for waypoint in coordinates:

            wp_list.append(
                {
                    "pos": waypoint.tolist(),
                    "action": {}
                }
            )


        route_dict = {
            "name": uav_route["properties"]["UAV_ID"] + "_route",
            "uav": uav_route["properties"]["UAV_ID"],
            "attributes": {
                "mode_landing": 0,
                "mode_yaw": 2,
                "mode_gimbal": 0,
                "idle_vel:": 5.0  # This value can be changed manually after the fact to change the speed (m/s)
            },
            "wp": wp_list
        }

        routes.append(route_dict)

    new_data["route"] = routes

    with open(os.path.splitext(geojson_path)[0]+"_t.json", 'w+') as fp:
        json.dump(new_data, fp, indent=2)

    return None

