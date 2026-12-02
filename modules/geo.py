import geojson as GJ
from shapely import LineString, get_coordinates
from modules.environment import EU2latlong
import numpy as np
import logging

logger = logging.getLogger()

# GEOJSON Documentation https://www.rfc-editor.org/rfc/rfc7946

"""
The flow should be: 
    routes = problem.get_UAV_routes()
    collection = routes_to_collection(routes)
    
    Either:
        dump_collection_to_geojson(filepath, collection)
    Or:
        dict(collection)

"""
# Set the GeoJson floating point precision to 12 decimals
GJ.geometry.DEFAULT_PRECISION = 12
logger.debug(f"Default GeoJSON print precision set to {GJ.geometry.DEFAULT_PRECISION} decimals.")

def routes_to_collection(routes: dict[tuple, LineString]) -> GJ.FeatureCollection:
    """
    It formats a set of UAV routes into a valid `FeatureCollection` that can be dumped directly
    into a GeoJSON. As of now, routes do not contain elevation.

    INPUTS:
        - `routes`: A dictinary containing each UAV route as a Shapely `LineString` in EPSG:3035 (Easting, Northing) coordinates.

    OUTPUTS:
        - `collection`: The resulting `FeatureCollection` containing all `LineString`(s) in EPSG:4326 (Longitude, Latitude) coordinates.
                    This can be either dumped into a `.json` file or converted into a regular Python `dict`.
    """

    features = []

    for uav_id, route in routes.items():

        if str != type(uav_id):
            raise TypeError(f"The UAV ID: {uav_id} is not a valid ID. It must be a string.")
        
        if LineString != type(route):
            raise TypeError(f"The route for the UAV ID: {uav_id} is not a Shapely LineString.")


        latlong = EU2latlong(get_coordinates(route))

        # GeoJSON uses longitude-latitude so we need to flip them.

        features.append(
            GJ.Feature(
                # Careful as LineString are also a type defined in shapely
                geometry = GJ.LineString(np.flip(latlong, 1).tolist()), 
                properties = {"UAV_ID": uav_id}
            )
        )
        # Geometry contains the actual LineString coordinates
        # while properties can be used to store miscelaneous data such 
        # as each unique UAV_ID associated with the route.

    feature_collection = GJ.FeatureCollection(features)
    
    return feature_collection


def dump_collection_to_geojson(filepath: str, collection: GJ.FeatureCollection):
    """
    Dumps and existing FeatureCollection into a file.

    INPUTS:
        - `filepath`: Path to the file. If it already exits it will be rewritten.
        - `collection`: The `FeatureCollection` to be dumped.
    """

    if str != type(filepath):
            raise TypeError(f"The file path is not a string")

    
    with open(filepath, 'w') as outfile:
        GJ.dump(collection, outfile, indent = 4)