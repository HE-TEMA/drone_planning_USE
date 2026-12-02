# UAVs Classes and Models

"""
The UAV Team is represented using the UAV_Team class. This class contains several UAV() instances, each with a unique ID, 
base and model assigned.
"""

class UAV_Model:
    def __init__(self, 
                navigation_speed: float = 1,
                inspection_speed: float = 1,
                detection_range:  float = 1,
                min_turn_radius:  float = 1,
                max_gradient:     float = 1,
    ):
        """
        UAV model abstraction. It contains all the necessary parameters to describe each model.

        Currently, it includes:
            - `navigation_speed`: Cruising speed in m/s (> 0)
            - `inspection_speed`: Safety speed for inspection in m/s (> 0)
            - `detection_range`: In meters
        """
        
        if 0 > navigation_speed: 
            raise ValueError(f"Invalid navigation speed {navigation_speed} < 0. Must be > 0.")

        if 0 > inspection_speed:
            raise ValueError(f"Invalid inspection speed {inspection_speed} < 0. Must be > 0.")
        
        if 0 > detection_range:
            raise ValueError(f"Invalid detection range {detection_range} < 0. Must be > 0.")
        
        self.__navigation_speed: float = navigation_speed
        "Cruising speed in m/s (> 0)"
        self.__inspection_speed: float = inspection_speed
        "Safety speed for inspection in m/s (> 0)"
        self.__detection_range: float = detection_range
        "In meters (> 0)"

    def get_navigation_speed(self) -> float:
        return self.__navigation_speed
    
    def get_inspection_speed(self) -> float:
        return self.__inspection_speed
    
    def get_detection_range(self) -> float:
        return self.__detection_range


class UAV():
    def __init__(self, id: str = "UAV_0", model: UAV_Model = UAV_Model(), base: str = "B"):
        """
        Each UAV is represented as a instance of this class. They are identified using unique IDs.

        PARAMETERS:
            - `id`: ID of the corresponding UAV. It must be different to all the ones in the receiving team.
            - `model`: Physical model of the UAV as an instance of `UAV_Model()`
            - `base`: Name of the assigned base. It must coincide with any of the bases defined in problem.
        """

        if str != type(id):
            raise TypeError(f"Invalid ID type {type(id)}. Expected str.")
        
        if UAV_Model != type(model):
            raise TypeError(f"Invalid UAV_Model type {type(model)}. Expected UAV_Model().")
        
        if str != type(base):
            raise TypeError(f"Invalid base name type {type(base)}. Expected str.")

        self.__id: str = id
        self.__model: UAV_Model = model
        self.__base: str = base

    # ------------------------ Setting parameter functions ---------------------------

    def set_id(self, id:str):

        if str != type(id):
            raise TypeError(f"Invalid ID type {type(id)}. Expected str.")
        
        self.__id = str(id)
        
    def set_model(self, model:UAV_Model):

        if UAV_Model != type(model):
            raise TypeError(f"Invalid UAV_Model type {type(model)}. Expected UAV_Model().")
        
        self.__model = model
    
    def set_base(self, base:str):

        if str != type(base):
            raise TypeError(f"Invalid base name type {type(base)}. Expected str.")

        self.__base = base

    # ----------------------------- Getting parameter functions -------------------------------
    
    def get_id(self) -> str:
        return self.__id
    
    def get_model(self) -> UAV_Model:
        return self.__model
    
    def get_base(self) -> str:
        return self.__base

           
class UAV_Team:
    # It always initializes as an empty dict to avoid adding non UAV instances to the list
    def __init__(self):
        """
        Represents a entire team of UAVs. It contains each of the UAV instances.
        The IDs of the UAVs must be unique.
        """

        self.__team: dict[str, UAV] = {}   # id: UAV Instance
        self.__bases: dict[str, tuple[float, float]] = {} # base: (x, y)

        return None

    # ------------------------ Parameter output functions ----------------------

    def get_UAV_count(self) -> int:
        """
        Returns the number of UAVs in the team.
        """
        return len(self.__team)
    
    def get_bases(self) -> dict[str, tuple[float, float]]:
        """
        Returns the bases in the team.
        """
        return self.__bases
        
    def get_list(self) -> dict[str, UAV]:
        """
        A Python `dict` containing the UAV instances included in the team keyed by their ID.
        """
        return self.__team
    
    def get_navigation_speeds(self) -> dict[str, float]:
        """
        A Python `dict` containing the navigation speeds of the UAVs included in the team keyed by their ID.
        """
        speeds = {}

        for uav in self:
            speeds[uav.get_id()] = uav.get_model().get_navigation_speed()

        return speeds
    
    def get_inspection_speeds(self) -> dict[str, float]:
        """
        A Python `dict` containing the inspection speeds of the UAVs included in the team keyed by their ID.
        """
        speeds = {}

        for uav in self:
            speeds[uav.get_id()] = uav.get_model().get_inspection_speed()

        return speeds

    
    def print(self):
        """
        Prints the details about each of the UAV included in the team.
        """

        print("----------------------------UAV Team------------------------------")
        for uav in self:
            print(" - ID: ", uav.get_id(), " Model: ", uav.get_model(), " Base: ", uav.get_base())
        print("------------------------------------------------------------------")

        return None
    
    # ------------------------ Adding UAVs functions ---------------------------

    def add_uav(self, uav: UAV):
        """
        Add a UAV to the team. It must have a ID that is different to any UAV that is already included in the team.

        INPUTS:
            - uav: A valid `UAV` instance with a unique ID.
        """

        if not uav.get_id() in self.__team:
            self.__team[uav.get_id()] = uav
        else:
            raise ValueError(f"The ID {uav.get_id()} is already defined in the team.")


        return None
    
    def add_base(self, base:str, pos:tuple[float, float]):
        """
        Add a base to the team. It must have a name that is different to any base that is already included in the team.

        INPUTS:
            - base: A valid `str` name of the base.
            - pos: A tuple with the x and y coordinates of the base.
        """

        if not base in self.__bases:
            self.__bases[base] = pos
        else:
            raise ValueError(f"The base {base} is already defined in the team.")

        return None

    # ------------------------ Removing UAVs functions ---------------------------
        
    def clear(self):
        """
        Removes all the UAVs from the team so it becomes empty.
        """
        self.__team = {}

    def remove_uav(self, id:str):
        """
        Removes the specified UAV (by its ID) from the team.
        """

        if str != type(id):
            raise TypeError(f"Invalid ID type {type(id)}. Expected str.")

        if id in self.__team:
            del self.__team[id]
        else:
            raise LookupError(f"The ID {id} does not exists in the team.")

    # ------------------------ UAV extraction functions ---------------------------

    def get_uav_by_id(self, id:str) -> UAV:
        """
        Retrieve a UAV instance identified by its ID.
        """

        if str != type(id):
            raise TypeError(f"Invalid ID type {type(id)}. Expected str.")

        if id in self.__team:
            return self.__team[id]
        else:
            raise LookupError(f"The ID {id} does not exists in the team.")

    # -------------------------------- Iterator definition -------------------------------------

    # Iterator method so we can use "for uav in uavs"

    class __UAV_iterator():

        def __init__(self, uavs: dict):
            """
            UAV Team iterator. It is automatically used in "for" loops.
            It is internal, you should not call it manually.
            """
            self.__data: list[UAV] = list(uavs.values())
            self.__iter_counter = 0
            self.__iter_max = len(self.__data)        

        # Iterator method so we can use "for uav in uavs".
        # This method just initialize things
        def __iter__(self):
            return self
        
        # Should give the next element each time it is called
        def __next__(self) -> UAV:
            # Sets maximum number of iterations
            if self.__iter_counter < (self.__iter_max):
                self.__iter_counter += 1
                return self.__data[self.__iter_counter-1]
            
            else:
                raise StopIteration

    def __iter__(self):
        return self.__UAV_iterator(self.get_list())