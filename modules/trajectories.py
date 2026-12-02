import numpy as np
import modules.dubins as DB
import copy
from shapely import LineString

def angle_to_x(v:np.ndarray):
    """
    Computes the angle (o to 2pi) that the vector v forms with x. Clockwise is positive
    """

    alpha = np.arccos(v[0] / np.linalg.norm(v))

    if v[1] < 0:
        alpha = 2 * np.pi - alpha

    return alpha

def remove_adjacent_duplicates(line: LineString) -> LineString:
        """
        Remove adjacent repeated points in a LineString.

        INPUTS:
            - `line`: A shapely LineString object.

        OUTPUTS:
            - A new LineString object with adjacent duplicates removed.
        """
        if not isinstance(line, LineString):
            raise TypeError("The input must be a LineString.")

        coords = list(line.coords)
        if not coords:
            return line

        new_coords = [coords[0]]
        for coord in coords[1:]:
            if coord != new_coords[-1]:
                new_coords.append(coord)

        return LineString(new_coords)

def get_Safe_Dubins_3D_Path(p1: np.ndarray, n1a: np.ndarray, p2: np.ndarray, n2a:np.ndarray,
                             min_turning_radius:float, g_max:float, **kwargs) -> np.ndarray:
    """
    Use Dubins paths to find a valid path to transition from the 3D-point p1 in the 2D-direction
    n1a to p2 in direction n2a. It checks for maximum height change and min turning radius 
    
    Outputs a NumPy array with the path and a boolean that is true if the maximum gradient is needed.
    """

    threshold = 1E9 # To deactivate it by now

    # Normalize direction in case they are not
    n1 = n1a / np.linalg.norm(n1a)
    n2 = n2a / np.linalg.norm(n2a)

    try:
        step_size = kwargs["step_size"]
    except:
        step_size = 1

    # Let's first try a regular dubins path with linear interpolation of height
    points2D, _, _, _  = DB.plan_dubins_path(p1[:2], n1, p2[:2], n2, min_turning_radius, step_size = step_size)

    # Check gradient
    d = compute_Path_Length(points2D) # The dubins function return lengths, but meh.
    
    dh_1 = p2[2]-p1[2]
    g = (dh_1) / d

    n_points = len(points2D[:,0])

    max_gradQ = np.abs(g) > g_max

    #print("gmax:", g_max)
    #print("g:", g)

    if not max_gradQ: # Safe

        heights = [p1[2]]
        for i in range(n_points-1):
            dh = g * np.linalg.norm(points2D[i+1] - points2D[i])
            heights.append(heights[-1] + dh)
        
        heights = np.array(heights)
        # print("hey")
        
    else:             # Too steep

        dh_2 = g_max*d * np.sign(p2[2]- p1[2])
        
        heights = [p1[2]]
        for i, point in enumerate(points2D[:-1]):
            dh = g_max * np.linalg.norm(points2D[i+1] - points2D[i]) * np.sign(p2[2]- p1[2])
            heights.append(heights[-1] + dh)

        heights = np.array(heights)

        if dh_2 > threshold:

            # If its is way too step, add an spiral
            h_diff = p2[2] - heights[-1]
            n_rev = int(np.ceil( h_diff / ( g_max * 2 * np.pi * min_turning_radius)))

            points3D = get_3D_Spiral_Path(np.append(points2D[-1], heights[-1]), n2, min_turning_radius, 
                                           True, n_rev, h_diff, step_size = step_size)

            points2D = np.concatenate((points2D, points3D[:,:2]))
            heights = np.concatenate((heights, points3D[:,2]))  

    return np.column_stack((points2D, heights)), max_gradQ

def compute_Path_Length(points:np.ndarray)->float:
    """
    Computes the aproximate length a discretized path given by points
    """
    length = 0
    for i in range(len(points[:,0])-1):
        length = length + np.linalg.norm(points[i]-points[i+1])

    return length

def get_Safe_Turn(p1: np.ndarray, n1: np.ndarray, p2:np.ndarray, n2:np.ndarray, R:float):

    # Check that n1 and n2 are normalized

    n1 = n1 / np.linalg.norm(n1)
    n2 = n2 / np.linalg.norm(n2)

    # Compute the angle:
    alpha = np.arccos(-np.dot(n1, n2))  # Take into account the direction of n2

    # Get the intersection S of the two lines:
    mu = np.linalg.solve(np.column_stack((n1,n2)), p2 - p1)
    s = p1 + mu[0] * n1

    # Get the distance to the initial tangent point and the center
    # of the circle
    x = R / np.tan(alpha / 2)
    d = np.sqrt(x*x + R*R)

    # Get such points
    t1 = s + x * n1
    c = s + d * (n1-n2) / np.linalg.norm(n1-n2)


    # Compute the circle vector that needs to be rotated
    phi = np.pi + alpha
    path = []

    n_points = 50
    for i in range(n_points + 1):
        path.append(rotation_2D(t1, c, -phi * i / n_points))

    path = np.array(path)

    return path

def get_Safe_Loiter_Alignment(p: np.ndarray, n: np.ndarray, p_loiter:np.ndarray,
                               loiter_radius:float, turning_radius:float, **kwargs):

    # https://observablehq.com/@donghaoren/common-tangent-lines-for-two-circles

    try:
        steps = kwargs["step_size"]
    except:
        steps = 0.5

    # Define the rotation circle center. First check which is closer
    c1 = p + turning_radius * np.array([n[1], -n[0]])
    c2 = p - turning_radius * np.array([n[1], -n[0]])

    if np.linalg.norm(c1-p_loiter) < np.linalg.norm(c2-p_loiter): 
        c = c1
        sign = +1
    else: 
        c = c2
        sign = -1

    list_all = find_Tangents_to_2Circles(c, turning_radius, p_loiter, loiter_radius)

    alphas = []
    for pair in list_all:

        alpha1 = angle_to_x(- sign * np.array([n[1], -n[0]]))
        alpha2 = angle_to_x(pair[0] - c)

        #print("p", pair[0], "a1", alpha1, "a2", alpha2)

        dalpha = alpha2 - alpha1

        if -1 == sign:
            if alpha2 < alpha1:
                phi = 2 * np.pi + dalpha
            else:
                phi = dalpha
        else:
            if alpha2 < alpha1:
                phi = -dalpha
            else:
                phi = 2 * np.pi - dalpha

        alphas.append(phi)

    #print(sign)
    #print(alphas)

    index_min = min(range(len(alphas)), key=alphas.__getitem__)
    alpha = alphas[index_min]

    #print(alpha)


    path = []

    n_points = int(np.floor(2 * np.pi * turning_radius / steps))
    for i in range(n_points + 1):
        path.append(rotation_2D(p, c, sign * alpha * i / n_points))

    path = np.array(path)
    
    #clkwiseQ = check_CLKWISE_or_CCLKWISE(p, c, t)
    return path, sign == 1, list_all

def find_Tangents_to_2Circles(p1:np.ndarray, r1: float, p2:np.ndarray, r2:float) -> list:
    """
    Finds all possible tangent point for two circles with straight lines. It outputs a list of tuples each
    of which contains the tangent points of the each line with the circles.  
    """

    # From here below, it is unused code.

    # Define all intermediate parameters:
    dplus = np.linalg.norm(p1-p2)**2 - (r1+r2)**2
    dminus = np.linalg.norm(p1-p2)**2 - (r1-r2)**2
    d1 = r1 * ( np.linalg.norm(p2)**2 - np.dot(p1, p2) )
    d2 = r2 * ( np.linalg.norm(p2)**2 - np.dot(p1, p2) )
    q = p1[0] * p2[1] - p1[1] * p2[0]

    # Different cases:

    if 0 > dplus and 0 > dminus:
        # No tangent lines
        # One circle is smaller than the other and totally inside the other
        return []
    
    if 0 > dplus and 0 == dminus:
        # 1 tangent lines
        # One circle is smaller than the other is inside the other and has a common point

        # Just one point
        return [((r2 * p1 + r1 * p2) / (r1+r2),)]
    
    if 0 > dplus and 0 < dminus:
        # 2 tangents lines
        # The two circles overlap and therefore no internal tangent lines

        # Only externals
        # Intersection

        
        if r1 == r2: # Intersection is at infinity, compute another way
            
            n = p2-p1
            n = n / np.linalg.norm(n)
            n_perp = np.array([n[1], -n[0]])

            t1p = p1 + r1 * n_perp
            t1m = p1 - r1 * n_perp
            t2p = p2 + r2 * n_perp
            t2m = p2 - r2 * n_perp 
    
        else: # intersection point is bound
            s = ( r1 * p2 - r2 * p1 ) / (r1 - r2)

            dp1s = np.linalg.norm(s-p1)
            n = (p1-s) / dp1s

            alpha = np.arcsin(r1 / dp1s)
            x1 = np.sqrt(dp1s**2-r1**2)
            x2 = np.sqrt(np.linalg.norm(s-p2)**2-r2**2)

            t1p = s + x1 * rotation_2D(n, [0,0], alpha)
            t1m = s + x1 * rotation_2D(n, [0,0], -alpha)
            t2p = s + x2 * rotation_2D(n, [0,0], alpha)
            t2m = s + x2 * rotation_2D(n, [0,0], -alpha)

        return [(t1p, t2p), (t1m, t2m)]
    
    if 0 == dplus and 0 < dminus:
        # 3 tangents lines 
        # The two circles share a common point

        # External lines
        if r1 == r2: # Intersection is at infinity, compute another way
            
            n = p2-p1
            n = n / np.linalg.norm(n)
            n_perp = np.array([n[1], -n[0]])

            t1p = p1 + r1 * n_perp
            t1m = p1 - r1 * n_perp
            t2p = p2 + r2 * n_perp
            t2m = p2 - r2 * n_perp
    
        else: # intersection point is bound
            s = ( r1 * p2 - r2 * p1 ) / (r1 - r2)

            dp1s = np.linalg.norm(s-p1)
            n = (p1-s) / dp1s

            alpha = np.arcsin(r1 / dp1s)
            x1 = np.sqrt(dp1s**2-r1**2)
            x2 = np.sqrt(np.linalg.norm(s-p2)**2-r2**2)

            t1p = s + x1 * rotation_2D(n, [0,0], alpha)
            t1m = s + x1 * rotation_2D(n, [0,0], -alpha)
            t2p = s + x2 * rotation_2D(n, [0,0], alpha)
            t2m = s + x2 * rotation_2D(n, [0,0], -alpha) 

        # Add the only internal one

        return [(t1p, t2p), (t1m, t2m), ((r2 * p1 + r1 * p2) / (r1+r2), )]

    else:
        # 4 tangents lines

        # External lines
        if r1 == r2: # Intersection is at infinity, compute another way
            
            n = p2-p1
            n = n / np.linalg.norm(n)
            n_perp = np.array([n[1], -n[0]])

            t1p = p1 + r1 * n_perp
            t1m = p1 - r1 * n_perp
            t2p = p2 + r2 * n_perp
            t2m = p2 - r2 * n_perp
    
        else: # intersection point is bound
            s = ( r1 * p2 - r2 * p1 ) / (r1 - r2)

            dp1s = np.linalg.norm(s-p1)
            n = (p1-s) / dp1s

            alpha = np.arcsin(r1 / dp1s)
            x1 = np.sqrt(dp1s**2-r1**2)
            x2 = np.sqrt(np.linalg.norm(s-p2)**2-r2**2)

            t1p = s + x1 * rotation_2D(n, [0,0], alpha)
            t1m = s + x1 * rotation_2D(n, [0,0], -alpha)
            t2p = s + x2 * rotation_2D(n, [0,0], alpha)
            t2m = s + x2 * rotation_2D(n, [0,0], -alpha) 

        # Internals

        dp1p2 = np.linalg.norm(p2-p1)
        n = (p2-p1) / dp1p2   
        d1 = r1 / (r1+r2) * dp1p2
        d2 = r2 / (r1+r2) * dp1p2

        alpha1 = np.arccos(r1 / d1)
        alpha2 = np.arccos(r2 / d2)
            
        t1p_i = p1 + r1 * rotation_2D(n, [0,0], alpha1)
        t1m_i = p1 + r1 * rotation_2D(n, [0,0], -alpha1)
        t2p_i = p2 + r2 * rotation_2D(-n, [0,0], alpha2)
        t2m_i = p2 + r2 * rotation_2D(-n, [0,0], -alpha2) 

        return [(t1p, t2p), (t1m, t2m), (t1p_i, t2p_i), (t1m_i, t2m_i)]

def get_3D_Spiral_Path(init_point: np.ndarray, n: np.ndarray, radius: float, clkwiseQ: bool,
                        n_rev: float, dheight: float, **kwargs) -> np.ndarray:
    """
    Creates an spiral trajectory based on certain parameters. The initial point is not included in the output
    """
    try:
        steps = kwargs["step_size"]
    except:
        steps = 1

    n_perp = np.array([n[1], -n[0]]) / np.linalg.norm(n)

    sign = (-1)**(1+clkwiseQ)

    points = []

    n_points = int(np.floor(2 * np.pi * radius* n_rev / steps))
    for i in range(n_points):
        point = rotation_2D(init_point[:2], init_point[:2] + sign * radius * n_perp, sign * n_rev * 2*np.pi *(i+1)/n_points)
        height = init_point[2] + dheight * (i+1) / n_points
        points.append(np.append(point, height))

    points = np.array(points)

    return points

def safe_Height_Change(p1: np.ndarray, p2: np.ndarray, g_max: float):

    # Check whether the height difference between p1 and p2 is too much
    d = np.linalg.norm(p1[:2]-p2[:2])
    g = p2[2]-p1[2] / d

    # if the difference if too much, change the altitude the maximum allowed
    # by g_max

    if np.abs(g) > g_max:
        points = [p1, np.append(p2[:2], g * d + p2[2])]
    else:
        points = [p1, p2]

    return points

def rotation_2D(point: np.ndarray, rot_point: np.ndarray, angle: float) -> np.ndarray:
    """
    Rotates the 2D "point" and "angle" through the "rot_point"
    """

    R = np.array([[np.cos(angle) , np.sin(angle)]
                 ,[-np.sin(angle), np.cos(angle)]])
    
    return copy.deepcopy(np.matmul(R, (point-rot_point))+rot_point)
    
def get_Path_Points(pos_i: np.ndarray, pos_f: np.ndarray, dx: float) -> np.ndarray:
    """
    Divides the a segment defined by two points pos_f and pos_i based onto n_points. Outputs the corresponding coordinates
    as an Nx3 or Nx2 array
    """

    delta_pos = pos_f - pos_i
    d = np.linalg.norm(delta_pos)

    # If the initial and final point are too close, just return the final point
    if d <= dx:
        return np.array([pos_f])

    # Get the number of point as the maximum number of dx length that fit within d
    n_points = int(np.floor(np.linalg.norm(delta_pos) / dx))

    # Return an array with all the points corresponding to taking n_points step of length dx along the segment
    # DOES NOT contain the initial point

    #print(np.array([pos_i + (i+1) * dx*delta_pos/d for i in range(n_points)]))
    #print(np.array([pos_f]))

    return np.concatenate((np.array([pos_i + (i+1) * dx*delta_pos/d for i in range(n_points)]), np.array([pos_f])))

def simulate_trajectory(points: np.ndarray, v: float, dt: float) -> np.ndarray:
    """
    Simulates the trajectory given a path and a velocity v. The time step is dt.
    
    INPUTS:
        - points: Nx3 NumPy array with the points of the path
        - v: Speed in m/s
        - dt: Time step in seconds.
    """

    # Get the number of points
    n_points = len(points[:,0])

    # Initialize the time and the position
    t = 0
    pos = points[0]

    # Initialize the list of points
    sim_points = [pos]

    # Iterate over the points
    for i in range(n_points-1):

        # Get the distance between the points
        d = np.linalg.norm(points[i+1] - points[i])
        n = (points[i+1] - points[i]) / d

        dl = v * dt
        for ds in np.arange(0, d, dl):
            sim_points.append(points[i] + ds * n)

    return np.array(sim_points)

from typing import Tuple

def path_to_scanned_mask(path: np.ndarray, grid: Tuple[np.ndarray, np.ndarray], detection_range: float) -> np.ndarray:
    """
    Converts a path into a scanned mask. The mask is a 2D NumPy array with the same shape as the grid. The scanned area
    is given by the points of the path and the radius of the sensor. The mask is a binary raster with 0 for unscanned
    and 1 for scanned areas.
    """

    # Get the grid
    X, Y = grid

    # Get the shape of the grid
    nx, ny = X.shape

    dx = X[1,0] - X[0,0]
    dy = Y[0,1] - Y[0,0]

    # Initialize the mask
    mask = np.zeros((nx, ny), dtype=int)

    # Iterate over the points of the path
    for point in path:

        # Get the coordinates of the point
        x, y = point[:2]

        # As indices
        ix = (x - X[0, 0]) / dx
        iy = (y - Y[0, 0]) / dy

        # In the current one for sure
        mask[int(ix), int(iy)] = 1

        # Find points that might be within range
        ixmin = max(0, int(ix - detection_range / dx))
        ixmax = min(nx - 1, int(ix + detection_range / dx))
        iymin = max(0, int(iy - detection_range / dy))
        iymax = min(ny - 1, int(iy + detection_range / dy))

        # Test points
        for kx in range(ixmin, ixmax + 1):
            for ky in range(iymin, iymax + 1):

                # Get the distance
                d = np.linalg.norm([X[kx, ky] - x, Y[kx, ky] - y])

                # Check if the point is within range
                if d <= detection_range:
                    mask[kx, ky] = 1

    return mask

def update_scanned_mask(mask: np.ndarray, point: np.ndarray, grid: tuple[np.ndarray, np.ndarray], detection_range: float) -> np.ndarray:
    """
    Updates the scanned mask with a new point. The mask is a 2D NumPy array with the same shape as the grid. The scanned area
    is given by the points of the path and the radius of the sensor. The mask is a binary raster with 0 for unscanned
    and 1 for scanned areas.
    """

    maskp = path_to_scanned_mask(np.array([point]), grid, detection_range)
    return mask | maskp