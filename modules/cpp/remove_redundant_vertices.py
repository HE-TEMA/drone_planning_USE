from shapely.geometry import LinearRing
import numpy as np
from math import isclose


def vectors_are_aligned(vector_1: np.ndarray, vector_2: np.ndarray)-> bool:
    """ Determines whether two vectors are aligned."""
    if (vector_1 != [0, 0]).all() and (vector_2 != [0,0]).all():
        dot_product_2 = np.dot(vector_1, vector_2) ** 2
        modulus_2 = np.dot(vector_1, vector_1) * np.dot(vector_2, vector_2)
        return isclose(dot_product_2, modulus_2, rel_tol=1e-3**2)
    else: # Degenerate case when one of the modulus is 0
        return (vector_1 == vector_2).all()


def remove_redundant_vertices(input_ring: LinearRing)-> LinearRing:
    """ Removes any vertices aligned with its neighbour vertices (and as such is contained inside the edge created by its neighbours)."""
    ring = np.array(input_ring.coords)
    length_poly = len(ring)
    simplified_ring = ([])

    # First vertex

    vector_1 = ring[0] - ring[length_poly - 1]
    vector_2 = ring[1] - ring[0]

    if not vectors_are_aligned(vector_1, vector_2):
        simplified_ring.append(ring[0])

    # Intermediate vertices

    for index in range(1, length_poly - 1):
        vector_1 = ring[index] - ring[index - 1]
        vector_2 = ring[index + 1] - ring[index]

        if not vectors_are_aligned(vector_1, vector_2):
            simplified_ring.append(ring[index])

    # Last vertex

    vector_1 = ring[length_poly - 1] - ring[length_poly - 2]
    vector_2 = ring[0] - ring[length_poly - 1]

    if not vectors_are_aligned(vector_1, vector_2):
        simplified_ring.append(ring[length_poly - 1])

    return LinearRing(np.array(simplified_ring))
