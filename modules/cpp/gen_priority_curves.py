import numpy
from scipy.optimize import bisect
from shapely import LinearRing, simplify
from .marching_squares import grid_to_isolines
from ..auxf import integrate

def integrate_region_within_isovalues(data: numpy.ndarray, dS: numpy.ndarray, lower_bound: float, upper_bound: float) -> float:
    """ Obtains the value of the double integral over the area within the isovalue bounds."""

    return integrate(numpy.ma.masked_outside(data, lower_bound, upper_bound).filled(0), dS)    # Fills all masked values to 0


def get_subregion_isovalues(data: numpy.ndarray, dS : numpy.ndarray, num_subregions: int, isovalue_threshold: float = 0)-> numpy.ndarray:
    """Generates num_subregion + 1 border isovalues for each of the subregions in a single array, with the first value being the maximum isovalue and the last being the isovalue threshold.
    
    The algorithm separates the region into equal search time subregions."""
    isovalues = numpy.zeros(num_subregions + 1)

    isovalues[0] = data.max()
    isovalues[-1] = isovalue_threshold

    subregion_search_time = integrate_region_within_isovalues(data, dS, isovalue_threshold, isovalues[0]) / num_subregions
    
    # Equal search time for all subregions
    for idx in range(1, num_subregions): # This assigns the values from 1 to num_subregion - 1 (0 and num_subregion are assigned outside of the loop)
        isovalues[idx] = bisect(lambda x: integrate_region_within_isovalues(data, dS, x, isovalues[idx - 1]) - subregion_search_time, isovalue_threshold, isovalues[idx - 1])

    return isovalues


def gen_priority_curves(data: numpy.ndarray, dS : numpy.ndarray, num_subregions: int, isovalue_threshold : float = 0)-> list[numpy.ndarray[LinearRing]]:
    """Generates the isolines corresponding to each of the subregions based on search preference.
    
    Each element of the output array is the set of isolines of said subregion."""
    isovalues = get_subregion_isovalues(data, dS, num_subregions, isovalue_threshold)

    subregions = []
    for subregion in range(num_subregions):        
        subregion_isoline = numpy.append(grid_to_isolines(data, isovalues[subregion]), grid_to_isolines(data, isovalues[subregion + 1]))
        subregions.append(subregion_isoline)

    return subregions