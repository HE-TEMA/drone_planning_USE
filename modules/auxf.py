"""
Generic auxiliary functions that do not lie in any of the other modules
"""
import numpy as np
from shapely.geometry import Polygon, Point
import copy

def integrate(f: np.ndarray, dS: np.ndarray) -> float:
    """
    Integration approximation of a function that has been discretized in any dimensions.

    INPUTS:
        - `f`: NumPy array with the discretized values of the function.
        - `dS`: The surface/volumen measure of the discretization of `R^n` that has been considered.
            It must must be given as a NumPy array with the same shape as `f`.

    OUTPUT:
        - `integral`: A float with value of the integral.
    """
    
    # Although the * operation already raises an error if `f` and `dS` do not have the correct shape
    # but I will check it anyways to make the error explicit.

    if f.shape != dS.shape:
        raise ValueError(f"The shape of 'f' ({f.shape}) and 'dS' ({dS.shape}) must match.")

    return np.sum(f * dS)

def simplex3D_area(p1: np.ndarray, p2: np.ndarray, p3: np.ndarray):
    """
    Computes the area of a simplex given by the three points that define it.

    INPUTS: 
        - `p1`, `p2`, `p3`: Three 3D points given as NumPy arrays.

    OUTPUT:
        - `area`: A float with the value of the area of the simplex.
    """

    return 0.5 * np.linalg.norm(np.cross(p3 - p1, p2 - p1))

def list_difference(og_list: list, items: list) -> list:
    """
    Auxiliary function. It removes a set of items from a list if they are within it
    as if it was a set difference.
    
    INPUTS:
        - `og_list`: The original list.
        - `item`: List with the items to remove.
    """
    list_copy = copy.deepcopy(og_list)

    for item in items:
        if item in list_copy: list_copy.remove(item)
        
    return list_copy

def poly(t:float, x: int, y: int, p_n: list[np.ndarray], lambd: float) -> float:
    """
    It defines the polynomial equation needed to compute `sigma = -log(t)` at each cell `(x, y)` given a value of lambda and
    the probabilities `P_n(x,y)` of `n` targets being at that cell. The original formula (2.25 for the case `P_{D|c} = 1-exp(-sigma))` 
    is in the Overleaf document.

    INPUTS:
        - `t = exp(-sigma(x,y))`: The value of sigma at cell `(x,y)`. Must be positive and it is not bound.
        - `p_n`: A list containing the probabilities of finding `n` targets at each cell as 2D arrays with fixed shape `(nx, ny)`.
        - `(x,y)`: The integral indeces labelling each cell implicitly defined by the arrays of `p_n`. They must be in the square `(0,0) x (nx, ny)`.
        - `lambd`: An adimensional paramater related to the total search spent. It is bound between `0` and `len(p_n)-1`.
    """

    if lambd < 0 or lambd > (len(p_n)-1):
        raise ValueError("The parameter lambda should be between '0' and 'len(p_n)-1'.")

    psum = 0
    for n, p_n in enumerate(p_n):
        psum += (n-lambd)*p_n[x,y]*t**n

    return psum

def order_areas_by_priority(areas: dict[str, float]) -> list:
    """
    Given a set of areas (by their name as `str`) and their priority level as a dictionary, it orders them
    by their priority value. Lower priority level are positioned first. 

    Priority values are ranged between `0` and `1`. The lower the value, the more priority it has.

    INPUTS:
        - `areas`: Dictionary where the priority value of each area is keyed with its name.

    OUTPUTS:
        - `ordered_area`: List containing the names of the areas in order.
    """

    return [x for _, x in sorted(zip(list(areas.values()), list(areas.keys())))]

def rasterize_to_mask(area: Polygon, grid: tuple[np.ndarray, np.ndarray]) -> np.ndarray:
    """
    Given a polygon and a grid, it rasterizes the polygon to a binary mask.

    INPUTS:
        - `area`: A Shapely Polygon object.
        - `grid`: A tuple with two NumPy arrays with the x and y coordinates of the grid.

    OUTPUT:
        - `mask`: A 2D NumPy array with `0` and `1` values.
    """

    mask = np.zeros(grid[0].shape, dtype = int)

    for i in range(grid[0].shape[0]):
        for j in range(grid[0].shape[1]):
            point = Point(grid[0][i,j], grid[1][i,j])
            if area.contains(point):
                mask[i,j] = 1

    return mask