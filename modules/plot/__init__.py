from matplotlib.pyplot import Axes
from matplotlib import patches
import numpy as np
from shapely import Polygon

def plot_grid_and_isolines(ax: Axes, grid: np.ndarray, rings: np.ndarray):
    """Plots the LinearRings given as a plot along with the grid as a heatmap for visualization/testing purposes."""
    for ring in rings:
        points_x, points_y = ring.coords.xy
        ax.plot(points_x, points_y, '.-')
    ax.imshow(grid, cmap='viridis', interpolation='bicubic')
    ax.set_xlim(0, grid.shape[0])
    ax.set_ylim(0, grid.shape[1])
    ax.set_aspect('equal')


def plot_polygon(ax: Axes, poly: Polygon, grid: np.ndarray):
    interior_area = patches.Polygon(np.array(poly.exterior.xy).T, fc="blue")
    ax.add_patch(interior_area)

    for hole in poly.interiors:
        hole_area = patches.Polygon(np.array(hole.xy).T, fc="white")
        ax.add_patch(hole_area)
        
    ax.set_xlim(0, grid.shape[0])
    ax.set_ylim(0, grid.shape[1])
    ax.set_aspect('equal')