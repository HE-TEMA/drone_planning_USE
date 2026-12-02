# This is where all the TSP-related code is stored

import pyscipopt as scip
import networkx as nx
import numpy as np
import copy
from itertools import combinations
from modules.uavs import UAV_Team
from modules.auxf import list_difference

        
def define_milp_from_graph(G: nx.MultiDiGraph, uavs: UAV_Team) -> tuple[scip.Model, dict, dict, dict]:
    """
    This functions defines the basic Mixed Integer Lineear Problem (without cost function nor
    subtour elimination constraints) for a given graph G and a UAV team.

    INPUTS: 
        - G: Networkx's `MultiDi(rectional)Graph` with the bases and areas to explore.
        - uasv: `UAV_Team` instance of the considered team. Each UAV must have a valid base.

    OUTPUTS:
        - milp: The corresponding MILP as a SCIP model.
        - Z: Dictionary with the SCIP variables for edge activation.
        - Y: Dictionary with the SCIP variables for node activation.
        - Wt: Time cost of each edge as a dictionary. 
    
    The keys to select edges in Z and Wt are strings with the format `uav_id`|`node_1`-`node_2`.
    The keys to select nodes in Y are strings with the format `uav_id`|`node`.
    """

    if not (nx.MultiDiGraph == type(G) or nx.DiGraph == type(G)):
        raise TypeError(f"Invalid Graph type {type(G)}. Expected MultiDiGraph (or DiGraph).")
    
    if UAV_Team != type(uavs):
        raise TypeError(f"Invalid UAV team type {type(uavs)}. Expected UAV_Team.")
        
    # Init SCIP model
    milp = scip.Model("PBA-MTSP")

    # SCIP Variables
    Z = {} # Edge activation
    Y = {} # Node activation

    # Time costs of each edge
    Wt = {}

    bases = []

    # Variables and weights INIT ----------------------------------------------------------------------
    for uav in uavs:

        bases.append(uav.get_base())

        Y[uav.get_id()+"|"+uav.get_base()] = 0.0
        for node in list_difference(list(G), [uav.get_base()]):
            Y[uav.get_id()+"|"+node] = milp.addVar(vtype = 'B', obj = 0.0, name = uav.get_id()+"Y"+node)

        

        for node1 in G:
            for node2 in G:
                Z[uav.get_id()+"|"+node1+"-"+node2] = 0.0
                Wt[uav.get_id()+"|"+node1+"-"+node2] = 0.0
    

    for (node1, node2, uav_id, cost) in G.edges(data = "time_cost", keys = True):

        if not(float == type(cost) or int == type(cost)): 
            raise TypeError(f"The cost for the edge {uav_id}|{node1}-{node2} has type {type(cost)}. Expected float.")
        
        if str != type(node1) or str != type(node2):
            raise TypeError(f"Nodes names are not strings. Given {type(node1)} and {type(node2)}.")
        
        # Graph is directional
        Z[uav_id+"|"+node1+"-"+node2] = milp.addVar(vtype = 'B', obj = 0.0, name = uav_id+"Z"+node1+"-"+node2)
        Wt[uav_id+"|"+node1+"-"+node2] = cost

    # -------------------------------------------------------------------------------------------------

    # Constraints--------------------------------------------------------------------------------------
    for uav in uavs:

        # Base contraints
                                      # Entering
        edges = list(dict.fromkeys(list(G.in_edges(uav.get_base()))))
        milp.addCons(
                scip.quicksum(
                    Z[str(uav.get_id())+"|"+edge[0]+"-"+edge[1]]
                    for edge in edges
                )
                == 
                1.0
        )
                                       # Exiting
        edges = list(dict.fromkeys(list(G.out_edges(uav.get_base()))))
        milp.addCons(
                scip.quicksum(
                    Z[str(uav.get_id())+"|"+edge[0]+"-"+edge[1]]
                    for edge in edges
                )
                == 
                1.0
        )

        # Node continuity
        for node in list_difference(list(G), [uav.get_base()]):

            Y[uav.get_id()+"|"+node] = milp.addVar(vtype = 'B', obj = 0.0, name = uav.get_id()+"Y"+node)

            edges = list(dict.fromkeys(list(G.in_edges(node))+list(G.out_edges(node))))
            milp.addCons(
                scip.quicksum(
                    Z[uav.get_id()+"|"+edge[0]+"-"+edge[1]]
                    for edge in edges
                )
                == 
                2 * Y[uav.get_id()+"|"+node]
            )

    for node in list_difference(list(G), bases):

        # TODO: Test if it is faster using the OLD or the NEW one.
        # I think I already tested this and the old one were faster eventhough they are more complex

        # Task completion 1
        edges = list(dict.fromkeys(list(G.in_edges(node))))

        milp.addCons(
            scip.quicksum(
                scip.quicksum(
                    Z[uav.get_id()+"|"+edge[0]+"-"+edge[1]]
                    for edge in edges
                )
                for uav in uavs
            )    
                == 
            1.0
        )

        # Task completion 1
        edges = list(dict.fromkeys(list(G.out_edges(node))))

        milp.addCons(
            scip.quicksum(
                scip.quicksum(
                    Z[uav.get_id()+"|"+edge[0]+"-"+edge[1]]
                    for edge in edges
                )
                for uav in uavs
            )    
                == 
            1.0
        )


    return milp, Z, Y, Wt

def add_mtz_subtour_constraints(G: nx.MultiDiGraph, milp: scip.Model, Z:dict, Y:dict, uavs: UAV_Team) -> dict:
    """
    Add a custom set of MTZ subtour eliminations constraints to an existing basic MILP.

    INPUTS: 
        - G: the original `nx.MultiDiGraph` of the MILP.
        - milp: The basic MILP as a `SCIP` Model.
        - Z: Dictionary with the SCIP variables for edge activation.
        - Y: Dictionary with the SCIP variables for node activation.
        - uasv: `UAV_Team` instance of the considered team. Each UAV must have a valid base.

    OUTPUTS:
        - P: Contains the SCIP variables that encode the position of the visited vertices within a route.

    The keys to select edges in Z aare strings with the format `uav_id`|`node_1`-`node_2`.
    The keys to select nodes in Y and P are strings with the format `uav_id`|`node`.
    """

    P = {}
    m = G.number_of_nodes()+50 # Upper bound for the P variables.

    # P and bases list init-------------------------------------------

    bases = []
    for uav in uavs:
        bases.append(uav.get_base())

        for node in G: 
            P[uav.get_id()+"|"+node] = 0.0

    
    for uav in uavs:
        for node in list_difference(list(G), bases):

            P[uav.get_id()+"|"+node] = milp.addVar(vtype = 'I', obj = 0.0, name = uav.get_id()+"P"+node)

    # Contraints -----------------------------------------------------

            # Base adjacent vertices position = 1 or 0
            milp.addCons(
                P[uav.get_id()+"|"+node]
                    >=
                Z[uav.get_id()+"|"+uav.get_base()+"-"+node]
            )

            # The position needs to be less than the total number of visited vertices
            milp.addCons(
                P[uav.get_id()+"|"+node]
                    <=
                scip.quicksum(
                    Y[uav.get_id()+"|"+v]
                    for v in G
                )
            )
            

        pairs = list(combinations(list_difference(list(G), bases), 2))

        # Relate the position of a vertex with the next in the route in both directions.
        for node1, node2 in pairs:
            milp.addCons(
                P[uav.get_id()+"|"+node1] - P[uav.get_id()+"|"+node2] + 1
                    <=
                m * (1 - Z[uav.get_id()+"|"+node1+"-"+node2])
            )

            milp.addCons(
                P[uav.get_id()+"|"+node2] - P[uav.get_id()+"|"+node1] + 1
                    <=
                m * (1 - Z[uav.get_id()+"|"+node2+"-"+node1])
            )

    return P

def set_cost_function(G: nx.MultiDiGraph, milp: scip.Model, Z:dict, P: dict, Wt:dict, uavs: UAV_Team):
    """
    Sets a custom cost function to an existing MILP problem. In this case, we want to compute
    the fastest routes withouth excessively compromising the priorities of each area.

    INPUTS: 
        - G: the original `nx.MultiDiGraph` of the MILP.
        - milp: The basic MILP as a `SCIP` Model.
        - Z: Dictionary with the SCIP variables for edge activation.
        - P: Contains the SCIP variables that encode the position of the visited vertices within a route.
        - Wt: Dictionary with the time costs for each edge.
        - uasv: `UAV_Team` instance of the considered team. Each UAV must have a valid base.

    The keys to select edges in Z and Wt are strings with the format `uav_id`|`node_1`-`node_2`.
    The keys to select nodes in P are strings with the format `uav_id`|`node`.
    """

    # This variable serves as the upper bound for the longest route. The idea is minimizing
    # it.
    M = milp.addVar(vtype = 'C', obj = 0.0, name = "M")

    edges = list(G.edges(data = False, keys = False))

    # Set it up as the upper bound
    for uav in uavs:
        milp.addCons(
            scip.quicksum(
                Wt[uav.get_id()+"|"+node1+"-"+node2] * Z[uav.get_id()+"|"+node1+"-"+node2]
                for (node1, node2) in edges
            )    
                <= 
            M
        )

    priorities = dict(G.nodes(data = "priority"))

    # Set it up as the cost function to be minimized with a term to trade some time
    # to follow the priority of the areas.

    # Take into account that lower priority values are to be visited first.
    milp.setObjective(
        M
        -
        scip.quicksum(
            priorities[node] * scip.quicksum(
                P[uav.get_id()+"|"+node]
                for uav in uavs
            )
            for node in priorities
        )
    )
    
    return None

def parse_solution(sol: scip.scip.Solution, Z: dict, uavs: UAV_Team) -> dict[str, list]:
    """
    It takes the SCIP.Solution instance of a problem and parses it into a human readible format.

    INPUTS:
        - sol: Optimal solution of a solved problem.
        - Z: Edge activation variables as a dictinary with the correct format.
        - uavs: The UAV Team used in the problem.

    OUTPUTS:
        - routes: A dictionary where each key-value represents the ID and unordered route of each UAV
        as a list of activated edges or vertices pairs. `{"UAV0": [("B", "A1"), ("A1, "A2"), ("A2", "B")], "UAV1": []}`.
    """
    routes = {str(uav.get_id()): [] for uav in uavs}

    for edge in Z:
        
        # If the dict value is not actually a SCIP variable
        # it is 0.0 by defition.
        if int == type(Z[edge]) or float == type(Z[edge]): value = 0.0
        else: 
            try: value = sol[Z[edge]]
            except: raise TypeError(f"The value for the key {edge} has type {type(Z[edge])}. Expected int, float or scip.var")

        # Check if it 1.0 or 0.0
        if np.abs(value - 1.0) < 1e-6: # To avoid floating point errors
            
            # Parse the edge
            edge_parts = edge.split("|")
            uav_ID = edge_parts[0]
            nodes = tuple(edge_parts[1].split("-"))

            routes[uav_ID].append(nodes) # If it 1.0, activate it in the corresponding route

    return routes

def order_route(route: list, base: str) -> list:
    """
    It takes a route as a list of vertices pairs and orders it so the base vertex is visited first and last.

    INPUTS:
        - route: As a list. Eg: `[("A1, "A2"), ("B", "A1"), ("A2", "B")]`.
        - base: The corresponding base name.

    OUTPUTS:
        - ordered_route: Ordered route in the same format as the one originally given. Eg: `[("B", "A1"), ("A1, "A2"), ("A2", "B")]`.
    """

    # If the the input is empty, return an empty list.
    if not route:
        return []

    from_nodes = copy.deepcopy([move[0] for move in route])
    to_nodes = copy.deepcopy([move[1] for move in route])

    # Find the base out edge to position it as the first move.
    idx = from_nodes.index(base)

    moves_left = copy.deepcopy(route[:idx] + route[idx+1 :])
    ordered_route = [route[idx]]

    search_node = to_nodes[idx]

    notBackQ = True
    while notBackQ:
        # Iterate the given route and append adjacent edges one by one

        idx = from_nodes.index(search_node)

        search_node = to_nodes[idx]
        ordered_route.append((from_nodes[idx], to_nodes[idx]))
        moves_left.remove((from_nodes[idx], to_nodes[idx]))

        # If it reached base again, stop.
        if base == to_nodes[idx]:
            notBackQ = False
            break

    return ordered_route

def order_routes(routes:dict, uavs: UAV_Team) -> dict[str, list]:
    """
    It applies the "order_route" function to all the routes in the "routes" dictionary.

    INPUTS:
        - routes: A dictionary where each key-value represents the ID and unordered route of each UAV.
        as a list of activated edges or vertices pairs. Eg: `{"UAV0": [["B", "A1"], ["A1, "A2"], ["A2", "B"]], "UAV1": []}.`
        - uavs: The corresponding `UAV_Team` instance.
    OUTPUTS:
        - ordered_routes: Ordered routes in the same format as `routes`.
    """
    ordered_routes = {}
    for uav in uavs:
        ordered_routes[uav.get_id()] = order_route(routes[uav.get_id()], uav.get_base())

    return ordered_routes


