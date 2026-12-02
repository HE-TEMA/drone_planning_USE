"""
This module contains all the functions and classes directly related with the model of the
environment: Coordinate tranformations, Grid definitions, etc.
"""

import numpy as np
import os
import requests
import rasterio
import itertools
import re
import pathlib
from scipy.interpolate import RectBivariateSpline, RegularGridInterpolator, griddata
from pyproj import CRS
from pyproj import Transformer
import time
import logging
from shapely import Polygon, LineString, get_coordinates

# -----------------------------------------------------
#            Coordinates transformations
# -----------------------------------------------------

# These are just objects that represent transformation from one CRS to another
latlong_to_EU = Transformer.from_crs(CRS.from_epsg(4326), CRS.from_epsg(3035))
EU_to_latlong = Transformer.from_crs(CRS.from_epsg(3035), CRS.from_epsg(4326))

def latlong2EU(latlon: np.ndarray) -> np.ndarray:
    """
    EPSG:4326 (Latitude, Longitude) to EPSG:3035 (Easting, Northing) coordinates conversion.
    Works with `Nx2` or `Nx3` arrays.

    INPUTS:
        - `latlon`: `Nx2` or `Nx3` Numpy array that contains the point or points with lat-lon coordinates.
        
    OUTPUT:
        - An array with the same format as the input containing the coodinates in EPSG:3035.

    The numerical error from conversion is in the order of several cm.
    """

    # One point
    if len(latlon.shape) == 1:
        # 2D
        if latlon.shape[0] == 2:
            EU = np.flip(np.array(latlong_to_EU.transform(latlon[0], latlon[1])))
        # 3D
        elif latlon.shape[0] == 3:
            EU = latlong_to_EU.transform(latlon[0], latlon[1])
            EU = np.array([EU[1], EU[0], latlon[2]])
        else: 
            raise ValueError(f"The points in the input are {latlon.shape[0]}-dimensional. Expected 2D or 3D.")

    # Several points
    elif len(latlon.shape) == 2:
        EU = np.zeros(latlon.shape)
        k = 0
        # 2D
        if latlon.shape[1] == 2:

            for point in np.array(latlong_to_EU.transform(latlon[:,0], latlon[:,1])).T:
                EU[k, :] = point[::-1]
                k += 1
        
        # 3D
        elif latlon.shape[1] == 3:

            for point in np.array(latlong_to_EU.transform(latlon[:,0], latlon[:,1])).T:
                EU[k, :] = np.array([point[1], point[0], latlon[k, 2]])
                k += 1

        else: 
            raise ValueError(f"The points in the input are {latlon.shape[1]}-dimensional. Expected 2D or 3D.")
    else:
        raise ValueError(f"The input has {len(latlon.shape)} indices. Expected <= 2.")
    
    return EU

def EU2latlong(eu_p: np.ndarray) -> np.ndarray:
    """
    EPSG:3035 (Easting, Northing) to EPSG:4326 (Latitude, Longitude) coordinates conversion.
    Works with `Nx2` or `Nx3`.

    INPUTS:
        - `eu_p`: `Nx2` or `Nx3` Numpy array that contains the point or points with (Easting, Northing) coordinates.
        
    OUTPUT:
        - An `Nx2` array with the same format as the input containing the EPSG:4326 coordinates.

    The numerical error from conversion is in the order of several cm.
    """

    # One point
    if len(eu_p.shape) == 1:
        # 2D
        if eu_p.shape[0] == 2:
            latlon = np.array(EU_to_latlong.transform(eu_p[1], eu_p[0]))
        # 3D
        elif eu_p.shape[0] == 3:
            latlon = EU_to_latlong.transform(eu_p[1], eu_p[0])
            latlon = np.array([latlon[0], latlon[1], eu_p[2]])
        else: 
            raise ValueError(f"The points in the input are {eu_p.shape[0]}-dimensional. Expected 2D or 3D.")

    # Several points
    elif len(eu_p.shape) == 2:
        latlon = np.zeros(eu_p.shape)
        k = 0
        points = np.array(EU_to_latlong.transform(eu_p[:,1], eu_p[:,0])).T
        # 2D
        if eu_p.shape[1] == 2:

            for point in points:
                latlon[k, :] = point
                k += 1
        
        # 3D
        elif eu_p.shape[1] == 3:

            for point in points:
                latlon[k, :] = np.array([point[0], point[1], eu_p[k, 2]])
                k += 1

        else: 
            raise ValueError(f"The points in the input are {eu_p.shape[1]}-dimensional. Expected 2D or 3D.")
    else:
        raise ValueError(f"The input has {len(eu_p.shape)} indices. Expected <= 2.")
    
    return latlon

# ------------------------------------------------------
#                     Topography
# ------------------------------------------------------

def get_elevation_from_API(latlon_coords: np.ndarray, **kwargs) -> np.ndarray:
    """
    Given a list of points in EPSG:4326 (Latitude-Longitude), it retrieves their elevation AMSL in meters from an API.
    If the request fails, it returns `np.zeros(len(latlon_coords))`.
    
    INPUTS: 
        - `latlon_coords`: `Nx2` or `Nx3` NumPy array where each row is a location in latlong coordinates.

    KWARGS:
        - `request_url`: A `str` with the request URL. By default it is https://api.opentopodata.org/v1/eudem25m?locations=
        which is the online OpenTopoData API. A custom URL can also be used to do requests to a local API.
        - `waitQ`: A boolean. If `True`, the code waits one second between requests. `True` by default.

    OUTPUTS:
        - `elevations`: A `Nx0` (1 axis) Numpy array with the elevation of each of given locations with the same ordering.
    """

    logger = logging.getLogger()

    # Check if the input shape is right
    if 2 != len(latlon_coords.shape): raise ValueError("The array must be indexed by two indeces.")
    if 2 != latlon_coords.shape[1] and 3 != latlon_coords.shape[1] : raise ValueError("The points must be 2D or 3D.")

    url = "https://api.opentopodata.org/v1/eudem25m?locations="
    waitQ = True

    # Wait 1 second?
    if "waitQ" in kwargs:
        if bool == type(kwargs["waitQ"]):
            waitQ = kwargs["waitQ"]
            logger.debug(f"Waiting: {waitQ}")
        else:
            raise TypeError(f"The type for 'waitQ' is {type(kwargs['waitQ'])}. Expected bool")

    # Check if custom URL is given.
    if "request_url" in kwargs:
        if str == type(kwargs["request_url"]):
            url = kwargs["request_url"]
            logger.debug(f"Using custom URL: {url}")
        else:
            raise TypeError(f"The type for 'request_url' is {type(kwargs['request_url'])}. Expected str")

    
    elevations = np.zeros(len(latlon_coords))
    
    # Sends m points per request to avoid extremely large urls
    m = 100

    r = 1
    while m * r <= len(latlon_coords):

        current_points = latlon_coords[m * (r-1): m * r]

        points_string = ""
        for point in current_points:
            points_string = points_string+f"{point[0]}"+','+f"{point[1]}"+'|'

        # request url
        request = url + points_string
        try:
            if waitQ: time.sleep(1)
            response = requests.get(request, timeout=10.0)
            logger.debug(f"Status code: {response.status_code}")
        except:
            logger.error("API Timeout or wrong request!. Returning `np.zeros()` array.")
            return None

        # if the response is positive, store heights in "elevation"
        
        if 200 == response.status_code and "error" not in response.json():
            for k in range(m):
                elevations[m * (r - 1) + k] = response.json()["results"][k]["elevation"]
            elevations = np.array(elevations)
        else: logger.error("Elevation update failed!")

        r += 1

    current_points = latlon_coords[m * (r-1):]

    points_string = ""
    for point in current_points:
        points_string = points_string+f"{point[0]}"+','+f"{point[1]}"+'|'

    # request url
    request = url + points_string
    try:
        if waitQ: time.sleep(1)
        response = requests.get(request, timeout=10.0)
        logger.debug(f"Status code: {response.status_code}")
    except:
        logger.error("API Timeout or wrong request!. Returning `np.zeros()` array.")
        return None

    # if the response is positive, store heights in "elevation"
    
    if 200 == response.status_code and "error" not in response.json():
        for k in range(len(latlon_coords[m * (r-1):])):
            elevations[m * (r - 1) + k] = response.json()["results"][k]["elevation"]
        elevations = np.array(elevations)
    else: logger.error("Elevation update failed!")
            
    return elevations

def get_elevation_from_data(coords: np.ndarray, **kwargs) -> np.ndarray:
    """
    Gets the elevation AMSL in meters of each point in `coords` directly from a local eudem25 dataset copy.
    
    INPUTS: 
        - `coords`: A `Nx2` NumPy array where each row (first index) are the coordinates in EPSG:3035 (Easting, Northing) of a point. 

    KWARGS:
        - `data_path`: Custom path to data. By default it takes the path `./data/eudem/`.

    OUTPUTS:
        - `elevations`: A `Nx0` (1 axis) Numpy array with the elevations of the given points with the same ordering.
    
    REFs: https://www.gpxz.io/blog/eudem
    """

    logger = logging.getLogger(__name__)

    # Check if custom path is used and if it is valid.
    srcpath = os.path.abspath("./data/eudem/")
    if "data_path" in kwargs:
        if str == type(kwargs["data_path"]):
            srcpath = os.path.abspath(kwargs["data_path"])
            logger.debug(f"Using custom path: {srcpath}")
        else:
            raise TypeError(f"The type of 'data_path' is {type[kwargs['data_path']]}. Expected str")

    elevations = []

    # For each point, we need to select the correct tile and sample its value. 
    for point in coords:

        # In both easting and northing, each tile covers 1.000.000 m
        nE = point[0] // 1E6 % 10
        nE = str(int(nE*1E6))
        nN = point[1] // 1E6 % 10
        nN = str(int(nN*1E6))

        tile = "N"+nN+"E"+nE+".tif"

        # By doing it this way, you avoid loading the entire tile into RAM.
        try:
            with rasterio.open(srcpath + "/" + tile) as img:
                for val in img.sample([(point[0], point[1])]):
                    
                    # Avoid weird values at sea level.
                    if val[0] < -1e3: 
                        h = 0
                    else:
                        h = val[0]
                    elevations.append(h)
        except:
            raise FileNotFoundError(f"Tile file not found: {tile}")

    return np.array(elevations)

def get_bb_elevation_from_data(bb_points: tuple[np.ndarray, np.ndarray], **kwargs) -> RectBivariateSpline:
    """
    Retrieves the elevation AMSL in meters for an entire rectangular area from a local eudem25 dataset copy and
    encodes it into a SciPy `RectBivariateSpline`.
    
    INPUTS: 
        - `bb_points`: A tuple with the bottom-left and top-right points (in any order) of the bounding box rectangle as
          two 2D NumPy arrays in EPSG:3035 coodinates (Easting, Northing). If they are given as 3D points, the third
          component is ignored. 

    KWARGS:
        - `data_path`: Custom path to the dataset. By default it takes the path `./data/eudem/`.

    OUTPUTS:
        - `elevations`: A Rectangular 2D Spline interpolation (`RectBivariateSpline` from SciPy) of the raw data.
    
    REFs: https://www.gpxz.io/blog/eudem
    """

    logger = logging.getLogger(__name__)

    # Check if custom path is used and if it is valid.
    srcpath = os.path.abspath("./data/eudem/")
    if "data_path" in kwargs:
        if str == type(kwargs["data_path"]):
            srcpath = os.path.abspath(kwargs["data_path"])
            logger.debug(f"Using custom path: {srcpath}")
        else:
            raise TypeError(f"The type of 'data_path' is {type[kwargs['data_path']]}. Expected str")

    # Check if exactly two points are given:
    if not 2 == len(bb_points): raise ValueError("'bb_points' does not contain exactly two values.")

    # Get bounding box.
    if 2 == len(bb_points[0]):
        x1, y1 = bb_points[0]
    elif 3 == len(bb_points[0]):
        x1, y1, _ = bb_points[0]
    else:
        raise ValueError("The first point is not 2D or 3D")
    
    if 2 == len(bb_points[1]):
        x2, y2 = bb_points[1]
    elif 3 == len(bb_points[1]):
        x2, y2, _ = bb_points[1]
    else:
        raise ValueError("The second point is not 2D or 3D")

    # top-right given first
    if x1 >= x2 and y1 >= y2:
        x1, x2 = x2, x1
        y1, y2 = y2, y1
    # bottom-left given first
    elif x1 <= x2 and y1 <= y2: None
    else:
        raise ValueError("The given points are inconsistent with the bottom-left and top-right points of a rectangle")

    # Check if everything is within the same tile
    # In both easting and northing, each tile covers 1.000.000 m
    tile1 = "N"+str(int((y1 // 1E6 % 10)*1E6))+"E"+str(int((x1 // 1E6 % 10)*1E6))+".tif"
    tile2 = "N"+str(int((y2 // 1E6 % 10)*1E6))+"E"+str(int((x2 // 1E6 % 10)*1E6))+".tif"

    if tile2 != tile1: 
        logger.error("Not all point are within the same tile. THIS CASE NEEDS IMPLEMENTATION.") # TODO
        raise NotImplementedError("Multitile sampling is not implemented.")
    
    logger.debug("Reading elevation data from "+tile1)

    try: 
        with rasterio.open(srcpath + "/" + tile1) as img:
            data = img.read(1, window = rasterio.windows.from_bounds(x1, y1, x2, y2, img.transform))
            data = np.flip(data.T, axis = 1) # As it is loaded as an image, the indexing follows the typical convention for them

            # Put sea level at correct numerical value
            data[np.abs(data) > 10000] = 0
    
    except:
        # raise FileNotFoundError(f"Tile file not found: {srcpath + "/" + tile1}")
        raise FileNotFoundError(f"Tile file not found: {srcpath}/{tile1}")

    logger.debug("Interpolating elevation data...")
    interp = RectBivariateSpline(np.linspace(x1, x2, len(data[:,0])), np.linspace(y1, y2, len(data[0,:])), data)

    return interp

def get_grid_elevation_from_data(meshgrid: tuple[np.ndarray, np.ndarray], **kwargs) -> np.ndarray:
    """
    Given a NumPy-defined meshgrid in EPSG:3035 coordinates it obtains the elevation data directly from a local eudem25 elevation dataset copy.
    
    INPUTS: 
        - `meshgrid = (X, Y)`: A tuple with two `Nx2` NumPy arrays where each point is a location (Easting, Northing) of the grid in meters.
        The elevation value is the one directly above each point. The indexing must be "ij".

    KWARGS:
        - `data_path`: Custom path to data. By default it takes the path `./data/eudem/`.

    OUTPUTS:
        - `elevations`: A 2D `Nx * Ny` NumPy array with the elevation of each of the points of the grid. Same shape as X and Y.

    https://www.gpxz.io/blog/eudem
    """

    logger = logging.getLogger(__name__)

    # Check if custom path is used and if it is valid.
    srcpath = os.path.abspath("./data/eudem/")
    if "data_path" in kwargs:
        if str == type(kwargs["data_path"]):
            srcpath = os.path.abspath(kwargs["data_path"])
            logger.debug(f"Using custom path: {srcpath}")
        else:
            raise TypeError(f"The type of 'data_path' is {type[kwargs['data_path']]}. Expected str")

    # For each point, we need to select the correct tile. Let's compute it.
    if 2 != len(meshgrid):
        raise ValueError("The meshgrid must contain both X and Y")
    
    X, Y = meshgrid

    if X.shape != Y.shape:
        raise ValueError("The shape of X and Y must coincide")

    # get bounding box
    x1, y1 = np.min(X.flatten()), np.min(Y.flatten())
    x2, y2 = np.max(X.flatten()), np.max(Y.flatten())

    # Check if everything is within the same tile
    # In both easting and northing, each tile covers 1.000.000 m
    tile1 = "N"+str(int((y1 // 1E6 % 10)*1E6))+"E"+str(int((x1 // 1E6 % 10)*1E6))+".tif"
    tile2 = "N"+str(int((y2 // 1E6 % 10)*1E6))+"E"+str(int((x2 // 1E6 % 10)*1E6))+".tif"

    if tile2 != tile1: 
        logger.error("Not all point are within the same tile.") # TODO
        raise NotImplementedError("Multitile sampling is not implemented.")
    
    elevations = np.zeros((X.shape[0]*X.shape[1], ))

    try:
        with rasterio.open(srcpath + "/" + tile1) as img:
            k = 0
            for val in img.sample(np.column_stack((X.flatten(), Y.flatten()))):
                elevations[k] = val[0]
                k += 1
    except:
            raise FileNotFoundError(f"Tile file not found: {tile1}")

    return np.array(elevations).reshape(X.shape)

def compute_cells_surface(tgrid: tuple[np.ndarray, np.ndarray], interp: RectBivariateSpline) -> np.ndarray:
    """
    Given a T-Grid and an interpolator for elevation. It computes the corresponding surface measure
    for the C-Grid.
     
    INPUTS:
        - `tgrid`: T-Grid given in the same format as `numpy.meshgrid` using 'ij' indexing. Its shape is `(nx, ny)`.
        - `interp`: The interpolator of the elevation.

    Outputs:
        - `dS`: The surface measure of each is cell as a NumPy array with shape `(nx-1, ny-1)`.

        
    C and T grids diagram:
    *                      Top - Left
    *                          T - - - - - T - - - ...
    *                          |           |
    *                          |     C     |     C
    *                          |           |
    *                          T - - - - - T - - - ...
    *                          |           |
    *                          |     C     |     C
    *                          .           .        .
    *                          .           .          .
    *                          .           .            .
    """
    

    if 2 != len(tgrid):
        raise ValueError("The T-Grid must contain both X and Y")
    
    X, Y = tgrid

    if X.shape != Y.shape:
        raise ValueError("The shape of X and Y must coincide")

    # C-Grid shaped
    dS = np.zeros((X.shape[0]-1, X.shape[1]-1))

    # We need to iterate over each of the cells

    for ix in range(dS.shape[0]):
        for iy in range(dS.shape[1]):

            nx, ny = 10, 10

            xs = np.linspace(X[ix, iy], X[ix+1, iy], nx)
            ys = np.linspace(Y[ix, iy], Y[ix, iy+1], ny)

            dx = xs[1]-xs[0]
            dy = ys[1]-ys[0]

            # Compute the surface area within that cell. Assumes a rectangular grid
            elevation = interp(xs, ys)

            dS[ix, iy] = np.sum(np.sqrt(1+np.abs(np.gradient(elevation, dx, axis = 0))**2 + np.abs(np.gradient(elevation, dy, axis = 1))**2) * dx * dy)
            

    return dS

def resample_path(path: LineString, sample_length: float) -> LineString:
    """"
    Resample the UAV path to have points every `resample_length` meters.
        
    INPUTS:
        - `path`: UAV path as a Shapely `LineString` in EPSG:3035 coordinates.
        - `resample_length`: Positive float that indicates the resample length in meters.

    OUTPUTS:
        - `resampled_path`: New UAV path as a Shapely `LineString` in EPSG:3035 coordinates.
    """

    # Check the inputs are right
    if not isinstance(path, LineString):
        raise TypeError("The path must be a Shapely LineString")
    if not isinstance(sample_length, (int, float)) or sample_length <= 0:
        raise ValueError("The sample length must be a positive number")

    coords = get_coordinates(path)
    new_path = []

    for k in range(len(coords)-1):
        d = np.linalg.norm(coords[k]-coords[k+1])

        if d > sample_length: # Resample if longer than sample length
            distances = np.arange(0, d, sample_length)
            n = (coords[k+1]-coords[k]) / d
            for d_k in distances:
                new_path.append(coords[k] + d_k * n)
            
        else:
            new_path.append(coords[k])

    return LineString(new_path)

def add_elevation_to_path(path: LineString, height: float = 0, **kwargs) -> LineString:
    """
    Takes a path and elevates it to a height `h` over the terrain (if available).

    INPUTS:
        - `path`: UAV path as a Shapely `LineString` in EPSG:3035 coordinates.
        - `h_min`: Minimum height above terrain in meters.
        - `h_max`: Miximum height above terrain in meters.
    
    No check is done to ensure that there is enough height difference between UAVs.

    KWARGS:
        - `data_path`: Custom path to data. By default it takes the path ./data/eudem/

    OUTPUTS:
        - `resampled_path`: New UAV path as a Shapely `LineString` in EPSG:3035 coordinates.
    
    """

    # Check the inputs are correct
    if not isinstance(path, LineString):
        raise TypeError("The path must be a Shapely LineString")
    if not isinstance(height, (int, float)) or height < 0:
        raise ValueError("The height must be a non-negative number")

    coords_2d = get_coordinates(path)
    elevation = get_elevation_from_data(coords_2d, **kwargs)
    coords_3d = np.column_stack((coords_2d, elevation + height))

    elevated_path = LineString(coords_3d)

    return elevated_path

# ------------------------------------------------------
#                  Occupancy grids
# ------------------------------------------------------

"""
They are provided as a .tif with GeoTiff metadata.
"""

def load_OG_from_tif(filepath: str, **kwargs) -> tuple[np.ndarray, tuple[np.ndarray, np.ndarray], dict]:
    """
    It reads the Occupancy Grid data from a given `.tif` file as a NumPy array. The data is sampled at a certain
    physical resolution or to maintain a certain shape.

    INPUTS:
        - `filename`: Path to the `.tif` file.

    KWARGS:
        If two are given, then the default value for 'shape' is used.
        - `shape` (Optional): The number osubdivision used for the discretization of the output grid as tuple `(length_x, length_y)`. 
            By default `(50, 50)`.
        - `res` (Optional): The resolution in meters for the resampling of the data. By default `10`.

    OUTPUTS:
        - `data`: A 2D NumPy array containing the OG data evenly spaced in ESPG:3035. Its shape is `(length_x, length_y)` using 'ij' indexing if
           the kwarg `shape` is given otherwise it is dependant on the physical dimensions of the actual OG.
        - `bounding_box`: A tuple with the bottom-left and top-right points of the the rectangle as two NumPy arrays
          in EPSG:3035 coodinates (Easting, Northing).
        - `metadata`: As a dict. It contains all the relevant metadata in a human-readable format.

    """

    # Open the file with Rasterio
    with rasterio.open(filepath) as ds:
        # Load the raw data
        long_min, lat_min, long_max, lat_max = ds.bounds

        # Create polygon contour of transformed bounding box rectangle
        transformed_bb = latlong2EU(np.array([[lat_min, long_min], [lat_max, long_min], [lat_min, long_max], [lat_min, long_max]]))
        
        # Get new bounding box using shapely bounds of previous polygon
        bounding_box = Polygon(transformed_bb).bounds
        xmin, ymin, xmax, ymax = bounding_box

        # Change bounding box structure to tuple of numpy arrays
        bounding_box = (np.array([xmin, ymin]), np.array([xmax, ymax]))

        res_presentQ = "res" in kwargs
        shape_presentQ = "shape" in kwargs

        if res_presentQ:
            res_value = kwargs["res"]
            if float != type(res_value):
                raise TypeError("The resolution must be a positive float")
            if res_value <= 0:
                ValueError("The resolution must be strictly positive")
        
        if shape_presentQ:
            shape_value = kwargs["shape"]
            if tuple != type(shape_value) or 2 != len(shape_value) or int != type(shape_value[0]) \
                or int != type(shape_value[0]):
                raise ValueError("The give shape must be 'tuple[int, int]'")
            if shape_value[0] <= 0:
                ValueError("'length_x' must be strictly positive")
            if shape_value[1] <= 0:
                ValueError("'length_y' must be strictly positive")

        if res_presentQ:
            if shape_presentQ:
                x = np.linspace(xmin, xmax, shape_value[0])
                y = np.linspace(ymin, ymax, shape_value[1])
            else:
                x = np.arange(xmin, xmax, res_value)
                y = np.arange(ymin, ymax, res_value)

        elif shape_presentQ:
            x = np.linspace(xmin, xmax, shape_value[0])
            y = np.linspace(ymin, ymax, shape_value[1])

        else:
            x = np.arange(xmin, xmax, 50)
            y = np.arange(ymin, ymax, 50)


        epsg3035_meshgrid = np.meshgrid(x, y, indexing="ij")
        epsg3035_coords = np.array(epsg3035_meshgrid).reshape(2,-1).T
        
        # Convert list back to latlong
        latlong_coords = EU2latlong(epsg3035_coords)

        # Use rasterio.sample to get data (invert coords to long-lat)
        data = np.array([data for data in ds.sample(latlong_coords[:,::-1])])

        # Reshape back to grid
        data = data.reshape(epsg3035_meshgrid[0].shape)

        # Get metadata from the file
        metadata = ds.meta

    return data, bounding_box, metadata

# ------------------------------------------------------
#                     Vegetation
# ------------------------------------------------------


tcd_colormap_points = np.array([
    [  0,   0,   0], #  0%
    [253, 255, 115], #  1%
    [248, 255, 115], #  2%
    [246, 255, 115], #  3%
    [241, 255, 115], #  4%
    [239, 255, 115], #  5%
    [234, 255, 115], #  6%
    [232, 255, 115], #  7%
    [227, 255, 115], #  8%
    [222, 255, 115], #  9%
    [220, 255, 115], #  10%
    [215, 255, 115], #  11%
    [213, 255, 115], #  12%
    [208, 255, 115], #  13%
    [206, 255, 115], #  14%
    [201, 255, 115], #  15%
    [197, 255, 115], #  16%
    [194, 255, 115], #  17%
    [190, 255, 115], #  18%
    [187, 255, 115], #  19%
    [183, 255, 115], #  20%
    [180, 255, 115], #  21%
    [176, 255, 115], #  22%
    [171, 255, 115], #  23%
    [169, 255, 115], #  24%
    [164, 255, 115], #  25%
    [161, 252, 111], #  26%
    [157, 252, 106], #  27%
    [154, 250, 102], #  28%
    [151, 250,  97], #  29%
    [148, 250,  92], #  30%
    [143, 247,  87], #  31%
    [140, 247,  82], #  32%
    [135, 245,  76], #  33%
    [133, 245,  73], #  34%
    [130, 245,  69], #  35%
    [126, 242,  63], #  36%
    [123, 242,  58], #  37%
    [118, 240,  53], #  38%
    [117, 240,  50], #  39%
    [113, 240,  46], #  40%
    [109, 237,  40], #  41%
    [106, 237,  36], #  42%
    [102, 235,  30], #  43%
    [ 99, 235,  26], #  44%
    [ 97, 235,  23], #  45%
    [ 93, 232,  19], #  46%
    [ 90, 232,  14], #  47%
    [ 86, 230,   9], #  48%
    [ 83, 230,   5], #  49%
    [ 76, 230,   0], #  50%
    [ 79, 227,   5], #  51%
    [ 77, 224,   9], #  52%
    [ 73, 219,  11], #  53%
    [ 72, 217,  15], #  54%
    [ 71, 214,  19], #  55%
    [ 70, 212,  23], #  56%
    [ 68, 209,  25], #  57%
    [ 67, 207,  29], #  58%
    [ 67, 204,  33], #  59%
    [ 66, 199,  36], #  60%
    [ 68, 196,  39], #  61%
    [ 66, 194,  41], #  62%
    [ 66, 191,  44], #  63%
    [ 66, 189,  47], #  64%
    [ 66, 186,  50], #  65%
    [ 65, 184,  51], #  66%
    [ 65, 181,  54], #  67%
    [ 64, 176,  56], #  68%
    [ 65, 173,  59], #  69%
    [ 65, 171,  62], #  70%
    [ 64, 168,  62], #  71%
    [ 65, 166,  65], #  72%
    [ 67, 163,  69], #  73%
    [ 69, 161,  72], #  74%
    [ 70, 158,  74], #  75% 
    [ 68, 156,  73], #  76%
    [ 66, 153,  70], #  77%
    [ 65, 150,  69], #  78%
    [ 64, 148,  69], #  79%
    [ 61, 145,  67], #  80%
    [ 59, 140,  64], #  81%
    [ 56, 138,  62], #  82%
    [ 55, 135,  61], #  83%
    [ 53, 133,  58], #  84%
    [ 52, 130,  59], #  85%
    [ 50, 128,  56], #  86%
    [ 49, 125,  55], #  87%
    [ 47, 122,  53], #  88%
    [ 46, 120,  52], #  89%
    [ 43, 117,  51], #  90%
    [ 42, 115,  50], #  91%
    [ 40, 112,  48], #  92%
    [ 38, 110,  46], #  93%
    [ 37, 107,  44], #  94%
    [ 36, 105,  44], #  95%
    [ 34, 102,  42], #  96%
    [ 32,  99,  40], #  97%
    [ 31,  97,  39], #  98%
    [ 29,  94,  38], #  99%
    [ 28,  92,  36], #  100%
])

tcd_colormap_values = np.arange(0, 100 + 1) / 100

# Truncate no longer seems useful as a separate function
def get_tile_name_from_coord(point_latlong: np.ndarray) -> str:
    """
    Generates the corresponding tile name of a coordinate in the following format:

    N{lat:.1f}E{long:.1f}.tif

    Where lat and long are the bottom-left coordinates of the tile. 

    INPUTS: 
        - point_latlong: The coordinate of a point (WGS84 / EPSG 4326). 
    OUTPUTS:
        - String containing the file name with its extension.
    """
    lat = point_latlong[0]
    long = point_latlong[1]

    return f"N{np.floor(lat * 10) / 10:.1f}E{np.floor(long * 10) / 10:.1f}.tif" 

def download_TCD_tile_from_API(tile_name: str, **kwargs) -> np.ndarray:
    """
    Downloads a Tree Cover density tile from the EEA WMS server from the tile name.
    A tile is a 1000x1000 .tif file of .1° width and height (in WGS84 coordinates).
    Tiles downloaded from:
    https://image.discomap.eea.europa.eu/arcgis/services/GioLandPublic/HRL_TreeCoverDensity_2018/ImageServer/WMSServer.

    INPUTS: 
        - tile_name: The name of the tile using the following format:
        N{lat:.1f}E{long:.1f}.tif
        Where lat and long are the bottom-left coordinates (WGS84 / EPSG 4326) of the tile. 

    KWARGS:
        - data_path: Custom path to data. By default it takes the path "./data/tcd_eea/".
    OUTPUTS:
        - None
    """

    # Get tile from position
    lat, long = [float(x) for x in re.match("N(.*)E(.*).tif", tile_name).groups()] 
    
    if "data_path" in kwargs:
        print("Tree Cover Density: Using custom path.")
        tcd_eea_folder = kwargs["data_path"]
    else:
        project_path = pathlib.Path(__file__).parent.parent.resolve()
        tcd_eea_folder = project_path.joinpath("data","tcd_eea")

    if not os.path.exists(tcd_eea_folder):
        os.makedirs(tcd_eea_folder)

    request = ("https://image.discomap.eea.europa.eu/arcgis/services/GioLandPublic/"
               "HRL_TreeCoverDensity_2018/ImageServer/WMSServer?"
               "request=GetMap"
               "&format=image/geotiff"
               "&Layers=HRL_TreeCoverDensity_2018:TCD_MosaicSymbology"
               f"&width={1000}"
               f"&height={1000}"
               "&crs=epsg:4326"
               f"&bbox={lat:.1f},{long:.1f},{lat + 0.1:.1f},{long + 0.1:.1f}")
 
    response = requests.get(request, timeout=10)
    if 200 == response.status_code:
            with open(tcd_eea_folder.joinpath(tile_name), "wb") as handle:
                [handle.write(data) for data in response.iter_content()]

            # Check whether the file is a valid raster file
            file = rasterio.open(tcd_eea_folder.joinpath(tile_name))
            file.close()
    else:
        response.raise_for_status()
            
    return None 

def get_TCD_from_data(epsg3035_coords: np.ndarray, **kwargs) -> np.ndarray:
    """
    Gets the tree cover densities for locations at epsg3035_coords.
    The function will search for the corresponding data inside the data_path. If no data 
    is found, it will download the necessary data from the EEA server.
    
    INPUTS: 
        - epsg3035_coords: A Nx2 NumPy array where each row is a location (Easting, Northing).

    KWARGS:
        - data_path: Custom path to data. By default it takes the path "./data/tcd_eea/".

    OUTPUTS:
        - densities: A Nx0 Numpy array with the Tree cover density expressed as a number contained between 
        0 and 1 of each of given locations with the same ordering.
    
    REFs: https://www.eea.europa.eu/en/datahub/datahubitem-view/b8a5a51f-0c8e-44bc-bac2-2afa6b9444da?activeAccordion=1083690%2C1082738
    """

    if "data_path" in kwargs:
        print("Tree Cover Density: Using custom path.")
        tcd_eea_folder = kwargs["data_path"]
    else:
        project_path = pathlib.Path(__file__).parent.parent.resolve()
        tcd_eea_folder = project_path.joinpath("data","tcd_eea")

    # Translate all points to latlong (WGS84)
    latlong_coords = EU2latlong(epsg3035_coords) 
    indexed_latlong_coords = [(i, coord[0], coord[1]) for i, coord in enumerate(latlong_coords)]
    densities = np.zeros((epsg3035_coords.shape[0]))

    # Sort based on coordinates for groupby
    indexed_latlong_coords.sort(key=lambda i_coord: get_tile_name_from_coord(np.array([i_coord[1], i_coord[2]])))
    for tile_name, indexed_tile_coords in itertools.groupby(indexed_latlong_coords, 
                                                    lambda i_coord: get_tile_name_from_coord(np.array([i_coord[1], i_coord[2]]))):
        if not os.path.exists(tcd_eea_folder.joinpath(tile_name)):
                download_TCD_tile_from_API(tile_name, **kwargs)

        with rasterio.open(tcd_eea_folder.joinpath(tile_name)) as img:
            idx_list, lat, long = zip(*indexed_tile_coords)

            unordered_rgb_values = [np.array(rgb_value) for rgb_value in img.sample(zip(long, lat))]
            unordered_density_values = griddata(tcd_colormap_points, tcd_colormap_values, unordered_rgb_values, method="nearest")

            for i, density_value in zip(idx_list, unordered_density_values):
                densities[i] = density_value

    return densities

def get_bb_TDC_from_data(bb_points: tuple[np.ndarray, np.ndarray], **kwargs) -> RegularGridInterpolator:
    """
    Gets the tree cover densitiy data spline for the area delimited by the bounding box.
    The function will search for the corresponding data inside the data_path. If no data 
    is found, it will download the necessary data from the EEA server.
    
    INPUTS: 
        - bb_points: A tuple with the bottom-left and top-right points of the the rectangle as two NumPy arrays
          in EPSG:3035 coodinates (Easting, Northing).

    KWARGS:
        - data_path: Custom path to the dataset. By default it takes the path "./data/tcd_eea/".

    OUTPUTS:
        - densities: A Rectangular Grid linear Interpolator (RegularGridInterpolator from SciPy) of the raw data.

    REFs: https://www.eea.europa.eu/en/datahub/datahubitem-view/b8a5a51f-0c8e-44bc-bac2-2afa6b9444da?activeAccordion=1083690%2C1082738
    """

    # Get bounding box
    x1, y1 = bb_points[0]
    x2, y2 = bb_points[1]

    tcd_resolution_meters = 10
    x = np.arange(x1, x2, tcd_resolution_meters)
    y = np.arange(y1, y2, tcd_resolution_meters)
    x = np.append(x, x2)
    y = np.append(y, y2)

    epsg3035_coords = np.array(np.meshgrid(x, y)).reshape(2,-1).T
    densities = get_TCD_from_data(epsg3035_coords, **kwargs)
    
    # When restoring the original grid shape this has to be reshape(y, x).T
    return RegularGridInterpolator((x, y), densities.reshape((len(y), len(x))).T) 

def get_grid_TCD_from_data(meshgrid: tuple[np.ndarray, np.ndarray], **kwargs) -> np.ndarray:
    """
    Gets the tree cover densities for a meshgrid = (X, Y) (NumPy format) EPSG:3035 coordinates.
    The function will search for the corresponding data inside the data_path. If no data 
    is found, it will download the necessary data from the EEA server.
    
    INPUTS: 
        - meshgrid = (X, Y): A tuple with two Nx2 NumPy arrays where each point is a location (Easting, Northing) of the grid in meters.

    KWARGS:
        - data_path: Custom path to data. By default it takes the path "./data/tcd_eea/".

    OUTPUTS:
        - densities: A 2D Nx * Ny NumPy array with the elevation of each of the points of the grid. Same shape as X and Y.

    REFs: https://www.eea.europa.eu/en/datahub/datahubitem-view/b8a5a51f-0c8e-44bc-bac2-2afa6b9444da?activeAccordion=1083690%2C1082738
    """

    epsg3035_coords = np.array([meshgrid]).reshape(2,-1).T

    densities = get_TCD_from_data(epsg3035_coords, **kwargs)
    return densities.reshape(meshgrid[0].shape)
