# In this file, the basic object that contains all the problem information is defined

import numpy as np
from modules.auxf import integrate, poly, order_areas_by_priority, rasterize_to_mask
from modules.tsp import tsp
from modules import uavs as UAVS
from modules import probability as PR
from modules.environment import compute_cells_surface, get_bb_elevation_from_data, add_elevation_to_path,\
    resample_path
from modules.cpp import merge_polygons, mcpp
from modules.cpp.gen_priority_curves import gen_priority_curves
from modules.trajectories import get_Safe_Dubins_3D_Path, remove_adjacent_duplicates
import modules.uavs as UAVS
import scipy as sci
import shapely
from shapely import LineString, get_coordinates
from shapely.ops import nearest_points
import networkx as nx
from itertools import combinations
import logging
from functools import reduce
import operator

    
class NoLibraryFilter(logging.Filter):
    def filter(self, record):
        # Exclude logs by matplotlib, PIL, etc
        return record.name.startswith('modules')
    
ch = logging.StreamHandler()
ch.addFilter(NoLibraryFilter())

logging.basicConfig(encoding="utf-8", level=logging.CRITICAL, handlers=[ch])

class Problem():
    """
    The object class that represents each problem instance. It contains all the parameters
    needed to completely define the problem and solve it.
    """

    def __init__(self):
        # Private attributes are defined using __ before the alphanumerical name


        # The grid is a (nx, ny) rectangular grid in epsg:3035 coordinates
        # and each point represents the center of each cell. This is the C-grid
        #
        #             o - - - - - o - - - - - o 
        #             |        lx |           |        x = C-Grid
        #         ly  |     x - - - - - x     |
        #             |           |           |        o = T-Grid
        #             o - - - - - o - - - - - o
        #                  lx          
        #
        # There is another grid, called the T-grid, given by the vertices of each cell. 
        # Their coordinates are easy to compute as the side of each cell is known:
        #
        #          lx = |p2_x - p1_x| / nx; ly = |p2_x - p1_x| / ny
        #
        # The T-grid expands one more column and row (nx+1, ny+1) than the C-grid (nx, ny).
        # Take a look to the Overleaf document for a better representation.

        self.__cgrid: tuple[np.ndarray[np.floating], np.ndarray[np.floating]] = None
        "Tuple where the first are the X components and the second are the Y components of the epsg:3035 coordinates of the C-Grid."
        self.__tgrid: tuple[np.ndarray[np.floating], np.ndarray[np.floating]] = None
        "Tuple where the first are the X components and the second are the Y components of the epsg:3035 coordinates of the T-Grid."

        self.__dx: float = None
        "X (Easting) size in meters of the grid cells."
        self.__dy: float = None
        "Y (Northing) size in meters of the grid cells."

        from scipy.interpolate import RectBivariateSpline
        self.__elevation_interp: RectBivariateSpline = None
        "The spline used to interpolate elevation values found at `self.__elevation`."
        self.__elevation: np.ndarray[float] = None
        "Elevation in meters ASML at each point in the T-grid."

        self.__dS: np.ndarray[float] = None
        """
        Surface measure in m^2 of cell in the C-Grid.
        The physical tgrid given by the discretization of space might not be uniform
        in the sense that the area within each cell is not homogeneous due to elevation changes.

        This attribute contains the true physical surface within each cell.
        """

        self.__last_total_finding_probability: float = None
        """
        Stores the last max. bound for the total probability of finding a target
        """

        self.__uavs_count: int = None
        "Number of UAV searchers."

        self.__uavs: UAVS.UAV_Team = None
        "UAV searchers."

        self.__target_pdfs: dict[str, np.ndarray[float]] = {}
        """
        It is a dictionary that contains each of the target pdfs as 2D numpy arrays with the same shape as the C-Grid
        as they are defined over it.
        """

        self.__p_n: list[np.ndarray[float]] = []
        """
        Contains the probability of "n" targets being in an specific cell.
        """

        self.__sigma: np.ndarray[float] = None
        """
        The sigma grid. Indicates how much effort UAVs should spend on each point of the C-grid.
        The units depends on the actual problem and interpretation. It is ranged between 0 and +Infinity.
        """

        self.__avg_sigma: np.ndarray[float] = None
        """
        The average sigma value within each polygon as an array defined over the C-Grid.
        """

        self.__uav_routes: dict[str, shapely.LineString] = {}
        "Python list of UAV routes. Each element is a MultiLineString containing the possible routes for each UAV."

        self.__logger: logging.Logger = logging.getLogger(__name__)

        self.__logger.debug("Initialized Problem class.")

        return None
    
    
    # --------------------------------------------------------------------------------------------
    #                                   Attribute Inputs
    # --------------------------------------------------------------------------------------------

    def set_region(self, bb_points: tuple[np.ndarray, np.ndarray], shape: tuple[int, int], **kwargs):
        """
        Define the region using a bounding box in EPSG:3035 coordinates. The bounding box is given by a tuple of the bottom-left and
        top-right points of the box. The area is then subdivided into several equally spaced cells.
        The surface measure of each area (contained surface) can be given manually or automatically computed using elevation datasets.

        INPUTS:
            - `bb_points`: A tuple with the EPSG:3035 coordinates of the bottom-left and top-right points of the area of interest.
            - `shape`: A tuple with the two integers that define the number of cells in each direction.

        KWARGS:
            - `dS`: (Optional) 
            -    + If given as a NumPy array it is the user-defined surface measure.
            -    + If given as a str and its value is "flat", it automatically defines the surface measure as flat.
        """

        if len(bb_points) != 2:
            raise ValueError("More than two points were given.")

        p1, p2 = bb_points

        if np.ndarray != type(p1):
            raise TypeError("The point P1 is not a NumPy array.")

        if len(p1.shape) != 1 or len(p1) != 2:
            raise ValueError(f"The point P1 is not a 2D point. Instead the shape of the input is: {p1.shape}")

        if np.ndarray != type(p2):
            raise TypeError("The point P2 is not a NumPy array.")

        if len(p2.shape) != 1 or len(p2) != 2:
            raise ValueError(f"The point P2 is not a 2D point. Instead the shape of the input is: {p2.shape}")

        if len(shape) != 2:
            raise ValueError("More than two shape integers were given.")

        nx, ny = shape

        if int != type(nx) or int != type(ny): raise TypeError("The shape numbers must be integers.") 

        self.__dx = np.abs(p1[0]-p2[0]) / nx
        self.__dy = np.abs(p1[1]-p2[1]) / ny

        # It is assumed that the grid is uniform but it can be extended to curved space if needed.
        # "ij" used to ensure that the grid can be accesed as if it was a function f(x_i, y_j) <-> f_ij

        self.__tgrid = np.meshgrid(np.linspace(p1[0], p2[0], nx+1), np.linspace(p1[1], p2[1], ny+1), indexing = 'ij')
        self.__cgrid = np.meshgrid(np.linspace(p1[0] + self.__dx/2, p2[0] - self.__dx/2, nx),
                                   np.linspace(p1[1] + self.__dy/2, p2[1] - self.__dy/2, ny), indexing = 'ij')

        if "dS" in kwargs:
            if "flat" == kwargs["dS"]: self.set_surface_measure(self.__dx * self.__dy * np.ones(shape))
            elif np.ndarray == type(kwargs["dS"]): self.set_surface_measure(kwargs["dS"])
            else: raise Exception("set_region: The given value of the argument 'dS' is not valid.")
            
        else: 
            # Give the user the option to change the path on each problem
            self.__elevation_interp = get_bb_elevation_from_data((p1, p2), **kwargs) 
            self.__elevation = self.__elevation_interp(self.get_T_grid()[0].flatten(),
                self.get_T_grid()[1].flatten(), grid = False).reshape(self.get_T_grid()[0].shape)

            raw_dS = compute_cells_surface(self.get_T_grid(), self.__elevation_interp)
            smooth_dS = sci.ndimage.gaussian_filter(raw_dS, np.sqrt(nx*ny)/40, mode = 'nearest')
            self.set_surface_measure(smooth_dS)

        return None
    
    def set_surface_measure(self, dS: np.ndarray):
        """
        Set the surface measure of an already defined T-Grid region. dS must be C-Grid shaped NumPy array.

        INPUTS:
            - `dS`: 2D NumPy array with the surface measure of each cell. It must have the same shape as the C-Grid
            and all its value positive.
        """

        # Check if it is an array
        if np.ndarray != type(dS): raise TypeError(f"The given dS is not a NumPy array. Instead it is: {type(dS)}")

        # Check if it contains only strictly positive values
        if (dS <= 0).any(): raise ValueError("The surface measure can only contain strictly positive values (> 0)")
    
        if self.get_C_grid()[0].shape == dS.shape:

            self.__dS = dS

        else: raise Exception("Either no region is yet defined or the shape of dS is not compatible with it.")

        return None

    def set_target_pdfs(self, pdfs: dict[str, np.ndarray[float]]):
        """
        Set the target location pdfs (2D NumPy arrays keyed by the unique target IDs)
        and computes the probabilities of "n" targets being at an specific location.

        INPUTS:
            -   `pdfs`: A dictionary where each key is a target ID and the value is the 2D NumPy array with its corresponding pdf.
        """

        # Check if it is the first time the pdf is set
        if type(None) == type(self.get_C_grid()): raise ValueError("The region must be defined first.")

        for target in pdfs:

            if type(target) != str: raise TypeError(f"The target ID {target} is not a string. Type: {type(target)}")
            if type(pdfs[target]) != np.ndarray: raise TypeError(f"The target pdf {target} is not a NumPy array. Type: {type(pdfs[target])}")

            # Check if all elements are positive
            if not (0 <= pdfs[target]).all(): raise ValueError(f"Negative values in the given p.d.f: {target}")

            # Check if it is normalized:
            norm = integrate(pdfs[target], self.__dS)
            if np.abs(norm - 1) > 1e-10: 
                self.__logger.info("Given p.d.f, "+target+", is not normalized. Normalizing with the same relative amplitudes.")

            self.__target_pdfs[target] = pdfs[target] / norm

        self.__p_n = PR.compute_p_n(self.get_target_pdfs(), self.get_surface_measure())

        return None

    def set_UAVs(self, uavs: UAVS.UAV_Team):
        """
        Set the number of UAVs. In the future, it will be possible to set different models for each UAV instead.

        INPUTS:
            - `uavs`: UAVs as a UAV_Team ojbect.
        """

        if type(uavs) != UAVS.UAV_Team: raise TypeError(f"Not a UAV_Team object. Instead it is: {type(uavs)}")

        self.__uavs_count = uavs.get_UAV_count()
        self.__uavs = uavs

        return None
    
    def set_sigma(self, sigma: np.ndarray):
        """
        Manually sets the value for sigma. The shape of sigma must match C-Grid's.
        In principle, sigma can only take positive values but no check is done here.
        If no grid has been previously defined, the function will raise an error.

        INPUTS:
            - `sigma`: 2D NumPy array with the sigma values. Its shape must match the C-Grid.
        """

        if sigma.shape != self.get_C_grid()[0].shape:
            raise ValueError(f"The given sigma array, with shape {sigma.shape}, must match the grid shape {self.get_C_grid()[0].shape}.")
        
        self.__sigma = sigma


    def define_problem(self, boundingbox: np.ndarray, uavs: UAVS.UAV_Team, pdfs: dict[str, np.ndarray[float]], **kwargs):
        """
        Defines the problem using the needed initial data.

        INPUTS:
            - boundingbox: A tuple with the EPSG:3035 coordinates of the bottom-left and top-right points of the T-Grid.
            - uavs: UAVs as a UAV_Team object.
            - pdfs: Each of target's location pdf as a 2D Numpy arrays defined over the C-Grid. Its shape defines the grid discretization.

        KWARGS:
            - dS: (Optional) 
                + If given as a NumPy array it is the user-defined surface measure.
                + If given as a str and its value is "flat", it automatically defines the surface measure as flat.
        """
        self.set_region(boundingbox, list(pdfs.values())[0].shape, **kwargs)
        self.set_target_pdfs(pdfs)
        self.set_UAVs(uavs)
        
        return None
  
    def compute_UAV_routes(self, priority_metric: str ='total_probability', zone_splitting: int = 5,
                            isovalue_threshold: float = 0, use_tsp: bool = True, **kwargs):
        """
        Calculates UAV routes using the latest sigma grid obtained via calling `iterate`.
        You can retrieve these routes later on by using get_UAV_routes().

        INPUTS:
            - `zone_splitting`: Before plotting the UAV routes, the sigma grid is divided into sets of zones of equal total integrated sigma,
                              and the path is routed through these zones. Each zone is divided based on the level curves of sigma.
                              This value determines how many divisions should be made. This does not determine the amount of zones generated,
                              as disjoint areas belonging to the same division will be treated as different zones.
                              For instance, a value of 2 means that the sigma grid will be divided into two sets of zones of equal total sigma before continuing.
            - `priority_metric`: The metric of zone priority to use. Higher values will mean that the algorithm will try
                               to visit them first. Valid values:
                - `"total_probability"`: The probability of finding the victim in the zone.
                - `"probability_per_time_unit"`: Similar to the previous one, but approximates how much the probability of finding the person changes over time.
            - `use_tsp`: For larger problems, the TSP-based priority ordering might be too slow. If `False`, a naive heuristic approach is used instead.
            If the product of the number of zones and the number of UAVs is too large or the number of areas is less than UAVs, the software will automatically switch
            to the heuristic approach.

        KWARGS:
            - range_multipliers = (k_min, k_max): As a tuple of positive floats. They determine the maximum and minimum sweeping width using `W = k*R`, where R
            is the detection range.

        """

        k_min, k_max = kwargs.get('range_multiplier', (0.1, 10))

        if not isinstance(k_min, (float, int)) or not isinstance(k_max, (float, int)):
            raise TypeError("The range multipliers must be positive floats or integers.")
        
        if k_min <= 0 or k_max <= 0:
            raise ValueError("The range multipliers must be positive.")
        
        if k_max < k_min:
            raise ValueError("k_max must be larger or equal to k_min.")


        sigma_grid = self.get_sigma()
        # Divide the grid in zones of equal integrated sigma value.
        zone_curves = gen_priority_curves(sigma_grid, self.__dS, zone_splitting, isovalue_threshold)
        
        self.__logger.debug("Generated priority curves.")
        areasp = []

        for zone in zone_curves:
            areasp.extend(
                merge_polygons(
                        [shapely.Polygon(self.grid_to_EU(np.array(ring.coords)+0.5)) for ring in zone]
                )
            )

        # Filter possible artifacts
        areas = []
        for area in areasp:
            if area.area > 9*self.__dx*self.__dy: # If the area is bigger than 9 cells, it is useful
                areas.append(shapely.simplify(area, 3, preserve_topology=True)) 


        self.__logger.debug(f"Generated {len(areas)} subregion areas.")
        # Now sort by the zone priority metric of each one of them
        def zone_priority_total_probability(area):
            # Use formula in Overleaf.
            p_sum = np.exp(self.sum_within_polygon(
                np.log(sum([np.exp(-k*sigma_grid)*p_k for k, p_k in enumerate(self.__p_n)])),
                area
            ))
 
            return p_sum
        
        def zone_priority_probability_per_time_unit(area):
            # Use formula in Overleaf.
            avg_p = np.exp(self.sum_within_polygon(
                np.log(sum([np.exp(-k*sigma_grid)*p_k for k, p_k in enumerate(self.__p_n)])),
                area
            )) / self.sum_within_polygon(sigma_grid * self.__dS, area)
            return avg_p
        
        def zone_priority_total_sigma(area):
            return self.sum_within_polygon(sigma_grid * self.__dS, area)
        
        if priority_metric == 'total_probability':
            zone_priority = zone_priority_total_probability
        elif priority_metric == 'probability_per_time_unit':
            zone_priority = zone_priority_probability_per_time_unit
        elif priority_metric == 'total_sigma':
            zone_priority = zone_priority_total_sigma
        else:
            raise Exception('Invalid zone_priority value given to compute_UAV_routes.')
        self.__logger.debug(f"{priority_metric} selected as zone priority function.")
        
         # TSP-based priority solver
        self.__avg_sigma = np.zeros(self.get_C_grid()[0].shape)

        if use_tsp and (len(areas)*self.get_UAV_count() < 20) and (len(areas) >= self.get_UAV_count()):
            # We need to construct the abstract graph whose vertices represent the visit of each priority area
            # while the edges represent the move of UAV "k" from one area to another. A set of additional vertices
            # are added as UAV bases.

            area_graph = nx.MultiDiGraph()
            avg_sigma = {}

            self.__logger.debug(f"Initiated area graph generation.")
            for n_area, polygon in enumerate(areas):
                self.__logger.debug(f"Adding node {n_area}.")

                avg_sigma["A"+str(n_area)] = self.average_within_polygon(sigma_grid, polygon)

                self.__avg_sigma = self.__avg_sigma + avg_sigma["A"+str(n_area)]*rasterize_to_mask(polygon, self.get_C_grid())

                area_graph.add_node(
                    "A"+str(n_area),
                    poly = polygon,
                    priority = zone_priority(polygon),
                )
                                          # This is just a productorial
            self.__last_total_finding_probability = 1-reduce(operator.mul, dict(nx.get_node_attributes(area_graph, "priority")).values(), 1)

            node_pairs = list(combinations(area_graph.nodes(data = False), 2))
            area_dict = nx.get_node_attributes(area_graph, "poly")

            # Let's define the UAV Team. As of now, all UAV will be the same model
            uavs = self.__uavs
            for uav in uavs:

                base = uav.get_base()

                area_graph.add_node(
                    base,
                    poly = None,
                    priority = 0.0
                )

                for node in area_dict:
                    area_graph.add_edge(
                        base, node,
                        uav.get_id(),
                        time_cost = 0  # Possible TODO: Add sweeping time cost. This can only be approximated
                    )                  # as we will need to know the planning beforehand to exactly compute it.

                    area_graph.add_edge(
                        node, base,
                        uav.get_id(),
                        time_cost = 0 # TODO
                    )

            self.__logger.debug("Completed area graph generation.")
            self.__logger.debug("Generated UAV_Team.")

            closest_points = {}
            for pair in node_pairs:
                
                # Compute the closest points between two areas
                point_pair = nearest_points(area_dict[pair[0]], area_dict[pair[1]])
                closest_points[pair[0]+"-"+pair[1]] = point_pair
                d = point_pair[0].distance(point_pair[1])

                for uav in uavs:
                    
                    # The time needed to move between areas is stored within the edge
                    area_graph.add_edge(
                        pair[0], pair[1],
                        uav.get_id(),
                        time_cost = d / uav.get_model().get_navigation_speed()
                    )

                    area_graph.add_edge(
                        pair[1], pair[0],
                        uav.get_id(),
                        time_cost = d / uav.get_model().get_navigation_speed()
                    )

            self.__logger.debug("Set up MILP.")

            # Set up the MILP
            tsp_milp, Z, Y, Wt = tsp.define_milp_from_graph(area_graph, uavs)
            P = tsp.add_mtz_subtour_constraints(area_graph, tsp_milp, Z, Y, uavs)
            tsp.set_cost_function(area_graph, tsp_milp, Z, P, Wt, uavs)

            # Solve it
            # tsp_milp.writeProblem("milp.lp")
            tsp_milp.hideOutput(True)
            tsp_milp.optimize()

            self.__logger.debug("Solved TSP MILP.")

            # Parse the solution.
            sol = tsp_milp.getBestSol()
            routes = tsp.parse_solution(sol, Z, uavs)
            routes = tsp.order_routes(routes, uavs)

            self.__logger.debug("Parsed solution.")

        else: # Heuristic priority ordering. It assigns areas one by one to UAVs

            areas_priority = {}
            area_dict = {}
            avg_sigma = {}

            self.__logger.debug(f"Using heuristic priority ordering.")

            # Assign a priority to each area and creates the list and dict
            for n_area, polygon in enumerate(areas):
                avg_sigma["A"+str(n_area)] = self.average_within_polygon(sigma_grid, polygon)
                self.__avg_sigma = self.__avg_sigma + avg_sigma["A"+str(n_area)]*rasterize_to_mask(polygon, self.get_C_grid())
                area_name = "A"+str(n_area)
                area_dict[area_name] = polygon
                areas_priority[area_name] = zone_priority(polygon)

            self.__last_total_finding_probability = 1-reduce(operator.mul, areas_priority.values(), 1)
            self.__logger.debug(f"The max bound for the probability of find at least one target is: {self.__last_total_finding_probability}.")
            ordered_areas = order_areas_by_priority(areas_priority)
            
            routes = {}

                    # This ensures that even is there are more UAV than area,
                    # the program continues.
                    #       |
                    #       v
            for i in range(min(self.__uavs_count, len(area_dict))):

                uav_id = list(self.__uavs.get_list().values())[i].get_id()
                base = list(self.__uavs.get_list().values())[i].get_base()
 
                # Assign the areas to each UAV based on the order of appaearence.

                route_list = ordered_areas[i::self.__uavs_count]
                routes[uav_id] = [(base, route_list[0])]
                for k, area in enumerate(route_list[1:]):
                    routes[uav_id].append((route_list[k], area))

                routes[uav_id].append((route_list[-1], base))
                

            area_pairs = list(combinations(list(area_dict.keys()), 2))
            closest_points = {}
            for pair in area_pairs:
                # Compute the closest points between two areas
                point_pair = nearest_points(area_dict[pair[0]], area_dict[pair[1]])
                closest_points[pair[0]+"-"+pair[1]] = point_pair

        # routes is a dictionary where each key-value represents the ID and the ordered route of each UAV
        # as a list of activated edges or vertices pairs.
        
        # Get the area order for each UAV and route through them
        self.__logger.debug(f"Initiated area route planning.")
        self.__uav_routes = {}
        bases_dict = self.__uavs.get_bases()

        for uav_id, areas in routes.items():
            
            positions = [] # TODO add actual starting UAV point 
            # Ignore first and last areas since that is the UAV's base, which has no actual polygonal representation

            detection_range = self.__uavs.get_list()[uav_id].get_model().get_detection_range()
            base_id = self.__uavs.get_list()[uav_id].get_base()
            origin = shapely.Point(bases_dict[base_id])

            if not areas[1:-1]:
                area = area_dict[areas[0][1]]
                sweeping_width = int(np.clip(detection_range / avg_sigma[areas[0][1]], k_min*detection_range, k_max*detection_range))
                positions.extend(map(lambda tuple: shapely.Point(tuple),
                                    shapely.get_parts(mcpp.plan_route(area, origin, origin, sweeping_width))[0].coords))
                self.__logger.debug(f"Route planned for {areas[0][1]}.")

            else:
                k = 0
                for area1, _ in areas[1:-1]:
                
                    if k == 0:
                        start_pos = origin
                    else:
                        try:
                            start_pos = closest_points[areas[k][0]+"-"+areas[k][1]][1]
                        except:
                            start_pos = closest_points[areas[k][1]+"-"+areas[k][0]][1]
                
                    try:
                        end_pos = closest_points[areas[k+1][0]+"-"+areas[k+1][1]][0]
                    except:
                        end_pos = closest_points[areas[k+1][1]+"-"+areas[k+1][0]][0]

                    area = area_dict[area1]
                    sweeping_width = int(np.clip(detection_range / avg_sigma[areas[k][1]], k_min*detection_range, k_max*detection_range))
                    positions.extend(
                        map(lambda tuple: shapely.Point(tuple),
                        shapely.get_parts(mcpp.plan_route(area, start_pos, end_pos, sweeping_width))[0].coords)
                    )
                    self.__logger.debug(f"Route planned for {area1}.")

                    k += 1
                
                # Add last area
                start_pos = positions[-1]
                sweeping_width = int(np.clip(detection_range / avg_sigma[areas[-1][0]], k_min*detection_range, k_max*detection_range))
                positions.extend(
                    map(lambda tuple: shapely.Point(tuple),
                    shapely.get_parts(mcpp.plan_route(area_dict[areas[-1][0]], start_pos, origin, sweeping_width))[0].coords)
                )

            positions.append(origin)
            
            positions_epsg3035 = [tuple(point.coords)[0] for point in positions]

            self.__uav_routes[uav_id] = LineString(positions_epsg3035)
            self.__logger.debug(f"Completed routes for uav: {uav_id}.")

    def __resample_paths(self, resample_length: float = 100):
        """
        Resample the UAV paths to have points every `resample_length` meters.
        
        INPUTS:
            - `resample_length`: Positive float that indicates the resample length in meters.
        """

        if not self.__uav_routes:
            raise ValueError("UAV routes have not been computed yet.")
        
        #Check if the input is valid
        if not isinstance(resample_length, (float, int)):
            raise TypeError("The given resample length must be a positive float or integer.")
        
        if resample_length <= 0:
            raise ValueError("The given resample length must be positive.")
        
        for uav_id, path in self.__uav_routes.items():
            self.__uav_routes[uav_id] = resample_path(path, resample_length)

    def __elevate_paths(self, h_min: float = 0, h_max: float = 0, **kwargs):
        """
        Take all the previously computed paths and elevate them to a height `h` over the terrain.
        The height is computed by dividing the range [h_min, h_max] into `problem.get_UAV_count()` different values.

        INPUTS:
            - `h_min`: Minimum height above terrain in meters.
            - `h_max`: Miximum height above terrain in meters.
        
            No check is done to ensure that there is enough height difference between UAVs.
        
        KWARGS:
            - `flat`: Boolean to consider the enviromment as flat. If `True`, no dataset is used.
            - `data_path`: Custom path to data. By default it takes the path ./data/eudem/
        """
        
        # Check if inputs are valid, including paths.
        if not self.__uav_routes:
            raise ValueError("UAV routes have not been computed yet.")
        
        if not isinstance(h_min, (float, int)) or not isinstance(h_max, (float, int)):
            raise TypeError("The given heights must be positive floats or integers.")
        
        if h_min < 0 or h_max < 0:
            raise ValueError("The given heights must be non-negative.")
        
        flatQ = False
        if 'flat' in kwargs:
                if kwargs['flat']:
                    flatQ = True
                    self.__logger.info("Flat environment considered. No terrain elevation will be added.")

        heights = np.linspace(h_min, h_max, self.get_UAV_count())
        k = 0
        for uav_id, path in self.__uav_routes.items():
            h  = heights[k]
            # Check if the kwargs if active
            if flatQ:
                coords_2d = get_coordinates(path)
                self.__uav_routes[uav_id] = LineString(np.column_stack((coords_2d, h*np.ones(len(coords_2d)))))
            else:
                self.__uav_routes[uav_id] = add_elevation_to_path(path, h, **kwargs)
            k += 1

    def __delete_duplicates(self):
        """
        Remove adjacent repeated points in all UAV paths.
        """

        for uav_id, path in self.__uav_routes.items():
            self.__uav_routes[uav_id] = remove_adjacent_duplicates(path)

    def __dubins_postprocess(self, **kwargs):

        r_max = 50
        g_max = 10
        
        for uav_id, path_linestring in self.__uav_routes.items():

            path = get_coordinates(path_linestring, include_z=True)
            
            # The first point is assumed to be the base and is therefore "ignored"
            n1 = (path[1] - path[0])[:2]
            n2 = (path[2] - path[1])[:2]

            positions,_ = get_Safe_Dubins_3D_Path(path[0], n1, path[1], n2, r_max, g_max, **kwargs)

            for i in range(1, len(path)-2):
                n1 = (path[i] - path[i-1])[:2]
                n2 = (path[i+2] - path[i+1])[:2]
                positions = np.concatenate((positions, get_Safe_Dubins_3D_Path(path[i], n1, path[i+1], n2, r_max, g_max, **kwargs)[0]))

            # Back to base
            n1 = (path[i] - path[i-1])[:2]
            n2 = (path[i+1] - path[i])[:2]
            positions = np.concatenate((positions, get_Safe_Dubins_3D_Path(path[i], n1, path[i+1], n2, r_max, g_max, **kwargs)[0]))

            self.__uav_routes[uav_id] = LineString(positions)

    def postprocess_paths(self, h_min: float = 0, h_max: float = 0, resample_length: float = 100, **kwargs):
        """
        Currently, it resamples and elevates the path of each UAV using the elevation dataset if available.
        It first resamples each path legs into points `resample_length` meters away. Then, it divides the
        range `[h_min, h_max]` into `problem.get_UAV_count()` values and assign that height above the terrain
        for each of the UAVs.

        INPUTS:
            - `h_min`: Minimum height above the terrain for the UAVs.
            - `h_max`: Maximum height above the terrain for the UAVs.
            If both heights are set to `None`, no elevation is done and the paths are set to z = 0.
            - `resample_length`: Distance in meters between resampled points.
            If set to `None`, no resample is done.

        No check is done to ensure that there is enough height difference between UAVs.

        KWARGS:
            - `flat`: Boolean to consider the enviromment as flat. If `True`, no dataset is used.
            - `data_path`: Custom path to data. By default it takes the path ./data/eudem/
        """

        # Check that the pre-paths are compute by checking if self.__uav_routes has a value
        if not self.__uav_routes:
            raise ValueError("UAV routes have not been computed yet.")

        # Check that the given heights and resample_lengths are positive floats:
        if not isinstance(h_min, (float, int)) or not isinstance(h_max, (float, int)) \
            or not isinstance(resample_length, (float, int, type(None))):
            raise TypeError("The given heights and resample length must be positive None, floats or integers.")
        
        if h_min < 0 or h_max < 0 or (resample_length is not None and resample_length <= 0):
            raise ValueError("The given heights must be non-negative and resample length must be positive.")

        # Check if resample is set to none
        if resample_length is not None:
            self.__resample_paths(resample_length)
        
        if h_min is not None and h_max is not None and h_min != 0 and h_max != 0:
            self.__elevate_paths(h_min, h_max, **kwargs)

        self.__delete_duplicates()
        #self.__dubins_postprocess(**kwargs)
                

    # --------------------------------------------------------------------------------------------
    #                            Attribute Outputs and Conversions
    # --------------------------------------------------------------------------------------------

    def grid_to_EU(self, coord_grid: np.ndarray[float])-> np.ndarray[float]:
        """
        Converts Nx2 coordinates relative to the T-Grid (array indeces) to EPSG:3035.

        INPUTS:
            - `coord_grid`: 2D coordinates of the point in respect to the grid. The coordinates
        are bounded by the T-Grid shape `0 <= x <= nx` and `0 <= y <= ny`.
        
        OUTPUTS:
            - `coord_epsg3035`: 2D EPSG:3035 coordinates for the cell center indexed by the input
        coordinates.

        Check the Overleaf document for more details.
        """

        # Check if input has the correct shape:
        if not ((len(coord_grid.shape) == 1 and len(coord_grid) == 2) or (len(coord_grid.shape) == 2 and coord_grid.shape[1] == 2)):
            raise ValueError(f"Invalid shape of the input coordinates: {coord_grid.shape}")

        grid = self.get_T_grid()
        shape = grid[0].shape

        """
        if len(coord_grid.shape) == 1:
            if (coord_grid).any() < 0 or (coord_grid[0] > shape[0]-1).any() or (coord_grid[1] > shape[1]-1).any():
                raise ValueError(f"Coordinates out of bounds")
        else:
            if (coord_grid).any() < 0 or (coord_grid[:,0] > shape[0]-1).any() or (coord_grid[:,1] > shape[1]-1).any():
                raise ValueError(f"Coordinates out of bounds")
        """

        x_min = grid[0][0,0]
        y_min = grid[1][0,0]

        epsg3035_origin = np.array([x_min, y_min])
        epsg3035_scale = np.array([self.__dx, self.__dy])

        return epsg3035_origin + coord_grid * epsg3035_scale
    
    def get_T_grid(self) -> tuple[np.ndarray, np.ndarray]:
        """
        Gets the T-Grid in the same format as numpy.meshgrid().
        """
        return self.__tgrid
    
    def get_C_grid(self) -> tuple[np.ndarray, np.ndarray]:
        """
        Gets the C-Grid in the same format as numpy.meshgrid().
        """
        return self.__cgrid
    
    def get_cell_size(self) -> tuple[float, float]:
        """
        Gets the two float with the length of the cells in each direction.
        """
        return (self.__dx, self.__dy)

    def get_target_pdfs(self) -> dict[str, np.ndarray[float]]:
        """
        Gets a dictionary storing each of the target pdfs.
        """
        return self.__target_pdfs
    
    def get_p_n(self) -> list[np.ndarray[float]]:
        """
        Gets the probabilities of finding "n" targets at an specific cell.
        """
        return self.__p_n

    def get_elevation_interpolator(self) -> sci.interpolate.RectBivariateSpline:
        """
        Ouputs the reference to the 2D interpolation of the elevation data.
        """
        return self.__elevation_interp
    
    def get_elevation(self) -> np.ndarray:
        """
        Gets the 2D NumPy array with the elevation of the T-Grid (has the same shape).
        """
        return self.__elevation

    def get_surface_measure(self):
        """
        Gets the 2D NumPy array of the physicial surfaces of the grid. C-Grid shaped.
        """
        return self.__dS
    
    def get_last_total_finding_probability(self):
        """
        Gets the last max. bound for the total probability of finding a target computed.
        """
        return self.__last_total_finding_probability

    def get_UAV_count(self):
        """
        Gets the number of UAVs used.
        """
        return self.__uavs_count
    
    def get_UAVs(self):
        """
        Gets the current UAV_Team.
        """
        return self.__uavs

    def get_sigma(self) -> np.ndarray[np.floating]:
        """
        Gets the current solution for the problem instance as a 2D C-Grid shaped NumPy array.
        """
        if np.ndarray != type(self.__sigma):
            self.__logger.info("Solution not yet computed, returning None.")

        return self.__sigma
    
    def get_avg_sigma(self) -> np.ndarray[np.floating]:
        """
        Gets the current solution averaged for the problem instance as a 2D C-Grid shaped NumPy array.
        """
        if np.ndarray != type(self.__avg_sigma):
            self.__logger.info("Not yet computed, returning None.")

        return self.__avg_sigma
    
    def get_UAV_routes(self) -> dict[str, shapely.LineString]:
        """
        Gets the routes possible for each one of the UAVs in the problem, previously computed with `computed_UAV_routes`.
        If none are available, it will return an empty dictionary.
        """
        if not self.__uav_routes:
            self.__logger.info("Routes not yet computed, returning empty dictionary.")

        return self.__uav_routes

    # --------------------------------------------------------------------------------------------
    #                             Sigma Solution computation functions
    # --------------------------------------------------------------------------------------------

    def sum_within_polygon(self, data: np.ndarray, polygon: shapely.Polygon) -> float:
        """
        Computes the sum of the data values within a given polygon using rasterization.

        INPUTS:
            - `data`: 2D NumPy array with the data values.
            - `polygon`: Shapely polygon object that defines the area of interest.
        OUTPUTS:
            - `sum`: The sum of the data values within the rasterized polygon.
        """

        if np.ndarray != type(data):
            raise TypeError(f"The given data is not a NumPy array. Instead it is: {type(data)}") 
        
        if shapely.geometry.polygon.Polygon != type(polygon):
            raise TypeError(f"The given polygon is not a Shapely polygon. Instead it is: {type(polygon)}")
        
        if len(data.shape) != 2:
            raise ValueError(f"The data array is not 2D. Instead it is {len(data.shape)}D")

        sum = 0
        for ix in range(data.shape[0]):
            for iy in range(data.shape[1]):

                # The index (ix, iy) is the center of the cell so it offset by 1/2 in each direction
                # with respect to the T-Grid coordinates.

                if polygon.contains(shapely.Point(self.grid_to_EU(np.array([ix + 0.5, iy + 0.5])))):

                    sum += data[ix, iy]

        return sum
    
    def average_within_polygon(self, data: np.ndarray, polygon: shapely.Polygon) -> float:
        """
        Computes the average of the data values within a given polygon using rasterization.
        using the surface measure as weights.

        INPUTS:
            - `data`: 2D NumPy array with the data values.
            - `polygon`: Shapely polygon object that defines the area of interest.
        OUTPUTS:
            - `average`: The average of the data values within the rasterized polygon.
        """

        if np.ndarray != type(data):
            raise TypeError(f"The given data is not a NumPy array. Instead it is: {type(data)}") 
        
        if shapely.geometry.polygon.Polygon != type(polygon):
            raise TypeError(f"The given polygon is not a Shapely polygon. Instead it is: {type(polygon)}")
        
        if len(data.shape) != 2:
            raise ValueError(f"The data array is not 2D. Instead it is {len(data.shape)}D")

        sum = 0
        surface = 0
        for ix in range(data.shape[0]):
            for iy in range(data.shape[1]):

                # The index (ix, iy) is the center of the cell so it offset by 1/2 in each direction
                # with respect to the T-Grid coordinates.

                if polygon.contains(shapely.Point(self.grid_to_EU(np.array([ix + 0.5, iy + 0.5])))):

                    sum += data[ix, iy]*self.__dS[ix, iy]
                    surface += self.__dS[ix, iy]

        if surface == 0 and sum == 0: return 1E-10 # To avoid /0 divisions

        return sum / surface


    def __compute_sigma_from_lambda(self, lambd: float):
        """
        Given each of the targets pdfs and a value of lambda, it computes the corresponding
        sigma distribution by iterating over the C-Grid and solving a polynomial equation
        for each point.

        INPUTS:
            -  `lambd`: The value of lambda to use in the computation. It is usually bounded between `0` and `n_t - 1`.
            `n_t` is the number of targets.

        OUTPUTS:
            - `sigma`: 2D NumPy array with the computed sigma values. It has the same shape as the C-Grid.
        """

        # As in this function we are not computing the final value of sigma, we can leave lambda unbound.
        # We need to check however that it is a number at least.
        if not type(lambd) in [float, int]: raise TypeError(f"The given lambda is not a float or int. Instead it is: {type(lambd)}")

        nx, ny = self.get_C_grid()[0].shape  

        sigma = np.zeros((nx, ny))
        for x in range(nx):
            for y in range(ny):
                try:
                    sigma[x,y] = -np.log(sci.optimize.brentq(poly, 0, 1, (x, y, self.__p_n, lambd)))
                except ValueError as e: 
                    if str(e) != "f(a) and f(b) must have different signs":
                        raise e # If something unexpected happened, raise the error.
                    else:
                        None # No root found, leave sigma as 0. This is intendeed.

        return sigma


    def __total_search_effort(self, lamb: float):
        """
        It computes the total used search effort for a sigma defined with a given fixed lambda.
        """
         
        np.seterr(divide = 'ignore') 
        sigma = self.__compute_sigma_from_lambda(lamb)
        np.seterr(divide = 'warn')

        sum = integrate(sigma, self.__dS)
        self.__logger.debug(f"Solver -> lam: {lamb}, sum: {sum}")

        return sum
    
    def iterate(self, available_SE: float):
        """
        Computes the search effort density (sigma) for the current status of the `Problem` instance using
        the available Search effort given as input.

        INPUTS:
            - available_SE: The total search effort available for the UAVs. It is a positive float.

        """
        if len(self.get_target_pdfs()) == 0:
            raise ValueError("The target pdfs must be defined before iterating.")
        
        if type(None) == type(self.get_UAV_count()):
            raise ValueError("The number of UAVs must be defined before iterating.")
        
        if type(None) == type(self.get_surface_measure()):
            raise ValueError("The surface measure must be defined before iterating.")
        
        def g(z):
            return self.__total_search_effort(z) - available_SE


        #Gmin = np.min(self.__p_n[0]*self.__dS)
        #lower_bound = Gmin / (1 + Gmin)
        lower_bound = 0
        upper_bound = len(self.__target_pdfs) # -1

        l0 = sci.optimize.brentq(g, lower_bound, upper_bound) 

        np.seterr(divide = 'ignore') 
        self.set_sigma(self.__compute_sigma_from_lambda(l0))
        np.seterr(divide = 'warn')

        self.__last_total_finding_probability = 1-np.exp(
            np.sum(
                np.log(sum([np.exp(-k*self.get_sigma())*p_k for k, p_k in enumerate(self.__p_n)]))
            )
        )
        
        