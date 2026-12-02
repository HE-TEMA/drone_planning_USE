# In this file, we define all the code necesary to parse an input file into a problem instance.
# The input file must follow the "input_archtype.json" in this folder.

from modules.solver import Problem
from modules.uavs import UAV, UAV_Team, UAV_Model
from modules.environment import latlong2EU
import json
import numpy as np
import logging

logger = logging.basicConfig()

def load_input_json(input_data) -> tuple[Problem, float, float, float]:
    """
    It loads the input JSON and returns it as a `Problem`.

    INPUTS:
        - `input_data`

    OUTPUTS:
        - `Problem`: The problem instance.
        - `max_SE`: The maximum search effort.
        - `hmin`:
        - `hmax`:
    """
    
    nx, ny = input_data["mission_parameters"]["discretization"]
    dataset_path = "../opentopodata/data/eudem/" 

    aoi = input_data["aoi"]
    p_lb = latlong2EU(np.array(aoi["lb"]))
    p_rt = latlong2EU(np.array(aoi["rt"]))

    lx = p_rt[0] - p_lb[0]
    dx = lx / nx

    ly = p_rt[1] - p_lb[1]
    dy = ly / ny

    dA = dx*dy

    uavs_data = input_data["mission_parameters"]["uavs"]

    uavs = UAV_Team()
    for uav_id, params in uavs_data.items():

        model = UAV_Model(
            params["avg_speed"],
            params["avg_speed"],
            params["detection_range"],
            params["min_turn_radius"],
            params["max_gradient"],           
        )

        uav = UAV(uav_id, model, "B_"+uav_id)
        uavs.add_uav(uav)
        uavs.add_base("B_"+uav_id, latlong2EU(np.array(params["base_pos"])))

    X, Y = np.meshgrid(
        np.linspace(p_lb[0], p_rt[0], nx),
        np.linspace(p_lb[1], p_rt[1], ny),
        indexing = 'ij'
    )
    pdfs_input = input_data["pdfs"]
    pdfs = {}
    for target_id, params in pdfs_input.items():

        ecc = params["e"]

        c = latlong2EU(np.array(params["center"]))

        nsg = np.array(params["great_ax"])
        sg = np.linalg.norm(nsg)
        if sg != 0: 
            nsg = nsg / sg
        else: 
            None

        nss = np.abs(ecc) * sg * np.array([nsg[1], -nsg[0]])

        ss = np.linalg.norm(nss)
        if ss != 0: 
            nss = nss / ss 
        else: 
            None

        normal = np.exp(-0.5*((X-c[0])*nsg[0] + (Y-c[1])*nsg[1])**2/sg**2 - 0.5*((X-c[0])*nss[0] + (Y-c[1])*nss[1])**2/ss**2)
        normal = normal / np.sum(normal) / dA # Normalize

        pdfs[target_id] = normal

    problem = Problem()
    problem.define_problem((p_lb, p_rt), uavs, pdfs, dS = "flat")

    max_SE = input_data["mission_parameters"]["max_SE"] 

    return problem, max_SE, input_data["mission_parameters"]["min_height_ag"] , input_data["mission_parameters"]["max_height_ag"]

def load_input_file(filepath:str) -> tuple[Problem, float, float, float]:
    """
    It loads the input file and returns it as a `Problem`.

    INPUTS:
        - `filepath`

    OUTPUTS:
        - `Problem`: T
    """
    try:
        with open(filepath, 'r') as file:
            input_data = json.load(file)
    except FileNotFoundError:
        raise FileNotFoundError(f"File not found: {filepath}")
    except json.JSONDecodeError:
        raise ValueError(f"Invalid JSON file: {filepath}")
    
    return load_input_json(input_data)