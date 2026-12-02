import matplotlib as Mpl
from modules.solver import Problem

def plot_region(problem: Problem, ax: Mpl.axes, **kwargs):
    """
    Plots the elevation and probability of not finding any target overlaid on top of it.
    If `pQ` (boolean) is given, `p_0` is shown or not.

    INPUTS:
        - `ax`: Matplotlib axes object where the plot will be drawn.

    KWARGS:
        - `pQ`: Boolean that determines if the probability of not finding any target at
            each point is shown or not.
    """

    Xt, Yt = problem.get_T_grid()

    if type(None) != type(problem.get_elevation()): 
        ax.pcolormesh(Xt, Yt, problem.get_elevation(), cmap = "gist_earth")

    p_color = None
    if "pQ" in kwargs:
        if True == kwargs["pQ"]:
            # If X and Y have one more column and row than data, each X,Y point are the vertex of a data pixel
            p_color = ax.pcolormesh(Xt, Yt, problem.get_p_n()[0], alpha=0.2, cmap = 'jet')

    ax.axis('equal')
    ax.set_xlim(Xt[0,0], Xt[-1,0])
    ax.set_ylim(Yt[0,0], Yt[0,-1])
    ax.set_title('Elevation + p_0')

    return p_color