from matplotlib import pyplot as plt, axes, figure
import numpy as np


def plot_OG(fig: figure.Figure, ax: axes.Axes, data: np.ndarray, bounding_box: tuple):
    """
    Plot a given Occupancy grid into an existing Matplotlib figure and axis.

    INPUTS: 
        - fig and ax: the Matplotlib figure and axis object to draw on.
        - data: Raw occupancy grid data as a 2D numpy array.
        - bounding_box: Tuple with the left-bottom and right-top points of the bounding box.
    """
    cmap = plt.cm.viridis

    # right, left, bottom, top
    extent = [bounding_box[0][0], bounding_box[1][0], bounding_box[0][1], bounding_box[1][1]]

    im = ax.imshow(data.T, origin="lower", extent=extent, cmap=cmap)
    cb = fig.colorbar(im, shrink=.5)
    cb.set_label('Probability of Flood/Fire')