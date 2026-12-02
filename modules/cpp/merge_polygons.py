from shapely import Polygon, LinearRing, STRtree, area
from nutree import Tree, Node

import numpy as np
import matplotlib.pyplot as plt
import matplotlib.patches as patches

def create_circle(center, radius, resolution= 10) -> LinearRing:
    array = []
    for idx in range(0, resolution):
        array.append((center[0] + radius * np.cos(2 * np.pi * (idx / resolution)), 
                     center[1] + radius * np.sin(2 * np.pi * (idx / resolution))))
    return LinearRing(array)


def plot_polygon(ax, poly):
    interior_area = patches.Polygon(np.array(poly.exterior.xy).T, fc="blue")
    ax.add_patch(interior_area)

    for hole in poly.interiors:
        hole_area = patches.Polygon(np.array(hole.xy).T, fc="white")
        ax.add_patch(hole_area)


def merge_polygons(polygons: tuple[Polygon]) -> list[Polygon]:
    """Given a tuple of polygons, treats them as holes or solids according to their hierarchy, and generates new polygons with holes in them accordingly"""
    # Create STR tree
    strtree = STRtree(polygons)

    unchecked_nodes = list(range(0, len(polygons))) # The order of strtree.geometries corresponds to the tree indices returned by other STRtree methods.

    # Create Polygon tree
    polygon_tree = Tree(-1) # -1 won't appear as a polygon index, this will act as the parent for all top level polygons

    while len(unchecked_nodes) > 0:
        node = unchecked_nodes[0]
        # 1. Get the root node that contains the current node
        root_node = node
        parent_nodes = strtree.query(strtree.geometries[root_node], predicate="within").tolist()
        parent_nodes.remove(root_node) # "within" also includes the current node itself
        
        while len(parent_nodes) > 0: 
            root_node = parent_nodes[0]
            parent_nodes = strtree.query(strtree.geometries[root_node], predicate="within").tolist()
            parent_nodes.remove(root_node)

        # 2. Get nodes in current branch
        current_branch_unchecked_nodes = strtree.query(strtree.geometries[root_node], predicate="contains").tolist()
        
        while len(current_branch_unchecked_nodes) > 0:
            current_node = current_branch_unchecked_nodes[0]

            # 3. Get leaf from current chain
            leaf_node = current_node
            current_node_children = strtree.query(strtree.geometries[leaf_node], predicate="contains_properly")

            while len(current_node_children) > 0:
                leaf_node = current_node_children[0]
                current_node_children = strtree.query(strtree.geometries[leaf_node], predicate="contains_properly")

            # 4. Get current chain
            current_chain_nodes = strtree.query(strtree.geometries[leaf_node], predicate="within").tolist()
            
            # 6. Sort the current chain    
            current_chain_nodes.remove(root_node)  # Remove last element of the chain to speed up the sort
            current_chain_nodes.sort(key=lambda node:area(strtree.geometries[node]))
            current_chain_nodes.append(root_node)

            # 7. Save the ordered chain inside the tree

            parent_node = polygon_tree
            while len(current_chain_nodes) > 0:
                node = current_chain_nodes.pop()
                node_in_tree = polygon_tree.find(node)
                if node_in_tree :
                    parent_node = node_in_tree
                else:
                    parent_node = parent_node.add(node)
                    current_branch_unchecked_nodes.remove(node)
                    unchecked_nodes.remove(node)
                
    # Generate polygons

    polygon_array = []
    for node in polygon_tree:
        if node.depth() % 2 == 1: # Odd-depth nodes are polygon contours, while even-depth nodes are holes
            polygon_contour = strtree.geometries[node.data].exterior
            polygon_holes = []
            for hole in node.children:
                polygon_holes.append(strtree.geometries[hole.data].exterior)
            
            polygon_array.append(Polygon(polygon_contour, polygon_holes))
    return polygon_array
