import numpy
from enum import Enum
import copy
from shapely import MultiLineString, LineString, Point, LinearRing
import shapely

class SquareEdge(Enum):
    """Indicates one of the edges of a square."""
    #     1
    #    ---
    # 4 |   | 2
    #   |   |
    #    ---
    #     3
    TOP = 1
    RIGHT = 2
    BOTTOM = 3
    LEFT = 4

    def start(self)  -> Point:
        match self:
            case SquareEdge.TOP | SquareEdge.LEFT:
                return Point([0, 0])
            case SquareEdge.RIGHT:
                return Point([1, 0])
            case SquareEdge.BOTTOM:
                return Point([0, 1])

    def end(self)  -> Point:
        match self:
            case SquareEdge.TOP:
                return Point([1, 0])
            case SquareEdge.LEFT:
                return Point([0, 1])
            case SquareEdge.RIGHT | SquareEdge.BOTTOM:
                return Point([1, 1])
            
    def interpolate(self, t) -> Point:
        s = self.start()
        e = self.end()

        return Point([s.x * (1 - t) + e.x * t, s.y * (1 - t) + e.y * t])

class Edge:
    """Indicates an edge parting from a point from an edge of a square to another."""
    # Creates an edge parting from the midpoint of a given edge to the midpoint of another.
    # Edge parameters: Values from 0-3. 
    def __init__(self, edge1: SquareEdge, edge2: SquareEdge):
        self.edge1 = edge1
        # Lambda: Interpolation factor. Should be between 0 and 1.
        # 0: Edge starts on the start of edge1. 1: Edge starts on the end of edge1. 0.5: Edge starts on the midpoint of edge1.
        self.lambda1 = 0.5
        self.edge2 = edge2
        self.lambda2 = 0.5

    def start(self) -> Point:
        return self.edge1.interpolate(max(min(self.lambda1, 0.9), 0.1))

    def end(self) -> Point:
        return self.edge2.interpolate(max(min(self.lambda2, 0.9), 0.1))
    
    def as_line(self, x, y) -> LineString:
        return LineString([shapely.transform(self.start(), lambda p: p + [x, y]), shapely.transform(self.end(), lambda p: p +[x, y])])


lookup_table = [
    # Cases taken from https://en.wikipedia.org/wiki/Marching_squares
    # Case 0
    [],
    # Case 1
    [Edge(SquareEdge.LEFT, SquareEdge.BOTTOM)],
    # Case 2
    [Edge(SquareEdge.RIGHT, SquareEdge.BOTTOM)],
    # Case 3
    [Edge(SquareEdge.LEFT, SquareEdge.RIGHT)],
    # Case 4
    [Edge(SquareEdge.TOP, SquareEdge.RIGHT)],
    # Case 5
    [Edge(SquareEdge.LEFT, SquareEdge.TOP), Edge(SquareEdge.BOTTOM, SquareEdge.RIGHT)],
    # Case 6
    [Edge(SquareEdge.BOTTOM, SquareEdge.TOP)],
    # Case 7
    [Edge(SquareEdge.LEFT, SquareEdge.TOP)],
    # Case 8
    [Edge(SquareEdge.LEFT, SquareEdge.TOP)],
    # Case 9
    [Edge(SquareEdge.BOTTOM, SquareEdge.TOP)],
    # Case 10
    [Edge(SquareEdge.LEFT, SquareEdge.BOTTOM), Edge(SquareEdge.TOP, SquareEdge.RIGHT)],
    # Case 11
    [Edge(SquareEdge.TOP, SquareEdge.RIGHT)],
    # Case 12
    [Edge(SquareEdge.LEFT, SquareEdge.RIGHT)],
    # Case 13
    [Edge(SquareEdge.BOTTOM, SquareEdge.RIGHT)],
    # Case 14
    [Edge(SquareEdge.BOTTOM, SquareEdge.LEFT)],
    # Case 15
    [],
]

def intersection_with_value(a, b, val) -> float:
    # val = a * (1-t) + b * t
    # solve for t
    # val = a - at + bt
    # t (b-a) = val - a
    # t = (val - a) / (b - a)
    return (val - a) / (b - a)


def grid_to_isolines(grid: numpy.ndarray, isovalue: float) -> numpy.ndarray[LinearRing]: # of `LinearRing`s
    """
    Converts a grid of values into an array of isolines, using the isovalue given and applying the marching squares algorithm.

    INPUTS: 
        - grid: A Numpy array containing floating point values following the convention grid[x][y].
        - isovalue: The border value of the generated isolines. Values greater than the isovalue are
        treated as 1s for the marching squares algorithm.
    OUTPUTS:
        - isolines: An array of the generated isolines.
    
    """

    # Pad array with zeros so that the algorithm always returns closed rings, even around the limits of the map
    grid = numpy.pad(grid, 1)

    lines = []
    # Indexes use the grid[col, row] = grid[x, y] convention
    for col in range(grid.shape[0] - 1):
        for row in range(grid.shape[1] - 1):
            square_data = grid[col:col+2, row:row+2]
            square_bits = square_data > isovalue
            lookup_idx = int(square_bits[0, 1]) + (int(square_bits[1, 1]) << 1) + (int(square_bits[1, 0]) << 2) + (int(square_bits[0, 0]) << 3)
            cell_edges = lookup_table[lookup_idx]

            for edge in cell_edges:
                edge = copy.deepcopy(edge)
                
                s = edge.edge1.start()
                e = edge.edge1.end()
                edge.lambda1 = intersection_with_value(square_data[int(s.x), int(s.y)], square_data[int(e.x), int(e.y)], isovalue)
                s = edge.edge2.start()
                e = edge.edge2.end()
                edge.lambda2 = intersection_with_value(square_data[int(s.x), int(s.y)], square_data[int(e.x), int(e.y)], isovalue)
                line = edge.as_line(col, row)
                # Offset by one to compensate the earlier pad
                lines.append(shapely.transform(line, lambda l: l - [1,1]))

    multilines = shapely.line_merge(MultiLineString(lines))
    return numpy.fromiter((LinearRing(line) for line in shapely.get_parts(multilines)), LinearRing, count=shapely.get_num_geometries(multilines))
