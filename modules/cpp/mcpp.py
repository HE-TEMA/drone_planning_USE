# from shapely import Polygon, MultiPolygon, LineString, MultiLineString, Point
# import subprocess
# import tempfile
# from tempfile import NamedTemporaryFile
# import pathlib
# import platform
# import os
# import requests
# import shutil
# import logging
#
# def plan_route(fly_zone: Polygon, start_pos: Point, end_pos: Point, sweeping_width: float = 100) -> MultiLineString:
#     """Plans an UAV route given a single flyzone. Returns the route calculated."""
#     logger = logging.getLogger(__name__)
#     uav_count = 1
#
#     # We first need to retrieve where the EAMCPP executable is located
#     cpp_path = pathlib.Path(__file__).parent.resolve()
#     exe_folder = cpp_path.parent.parent.joinpath("cache")
#     if not os.path.exists(exe_folder):
#         os.makedirs(exe_folder)
#
#     template = open(cpp_path.joinpath("mcpp_config_template.yaml")).read()
#     system = platform.system()
#     match system:
#         case "Windows":
#             executable_path = exe_folder.joinpath("eamcpp.exe")
#             if not os.path.exists(executable_path):
#                 # Download from GitHub releases if not present
#                 logger.info("Downloading EAMCPP for Windows...")
#                 download_link = "https://github.com/aleokdev/EnergyAwareMCPP/releases/latest/download/eamcpp_windows.exe"
#                 response = requests.get(download_link, stream=True)
#                 with open(executable_path, "wb") as handle:
#                     for data in response.iter_content():
#                         handle.write(data)
#
#         case "Linux":
#             executable_path = exe_folder.joinpath("eamcpp")
#             if not os.path.exists(executable_path):
#                 # Download from GitHub releases if not present
#                 logger.info("Downloading EAMCPP for Linux...")
#                 download_link = "https://github.com/aleokdev/EnergyAwareMCPP/releases/latest/download/eamcpp_linux"
#                 response = requests.get(download_link, stream=True)
#                 with open(executable_path, "wb") as handle:
#                     for data in response.iter_content():
#                         handle.write(data)
#                 os.chmod(executable_path, 0o755)
#
#         case _:
#             raise NotImplementedError("EAMCPP is not compiled for your '{}' system".format(system))
#
#     # Now we create a temp directory to hold all the results
#     temp_dir = tempfile.mkdtemp(prefix="eamcpp")
#
#     # Create a CSV file with the area given
#     fly_zone_file = NamedTemporaryFile("w", delete=False, dir=temp_dir) # delete_on_close is ignored if delete is false
#     fly_zone_str = ""
#     for (x, y) in fly_zone.exterior.coords:
#         fly_zone_str += "{},{}\n".format(x, y)
#     fly_zone_file.write(fly_zone_str)
#     fly_zone_file.close()
#
#     no_fly_zones_fnames = []
#     for hole in fly_zone.interiors:
#         no_fly_zone_file = NamedTemporaryFile("w", delete=False, dir=temp_dir)
#         fly_zone_str = ""
#         for (x, y) in hole.coords:
#             fly_zone_str += "{},{}\n".format(x, y)
#         no_fly_zone_file.write(fly_zone_str)
#
#         no_fly_zones_fnames.append(no_fly_zone_file.name)
#         no_fly_zone_file.close()
#
#     # Also create a config file from the template
#     config = template.format(fly_zone_filename='"' + fly_zone_file.name.replace('\\', '\\\\') + '"',
#                             no_fly_zones_filenames=no_fly_zones_fnames, uav_count=uav_count,
#                             start_x=start_pos.x,
#                             start_y=start_pos.y,
#                             end_x = end_pos.x,
#                             end_y = end_pos.y,
#                             sweeping_width = sweeping_width)
#
#     config_file = NamedTemporaryFile("w",  delete=False, dir=temp_dir)
#     config_file.write(config)
#     config_file.close()
#
#     # Feed everything to the EAMCPP algorithm
#     process = subprocess.Popen([str(executable_path), config_file.name], stdout=subprocess.PIPE, cwd=temp_dir, stderr=subprocess.STDOUT)
#
#     # https://stackoverflow.com/a/21978778
#     with process.stdout as pipe:
#         for line in iter(pipe.readline, b''): # b'\n'-separated lines
#             logger.debug(line.decode('utf-8').rstrip())
#
#     process.wait()
#
#     # Extract the routes given
#     paths = []
#     for path_i in range(uav_count):
#         with open(pathlib.Path(temp_dir).joinpath("path_{}.csv".format(path_i))) as f:
#             csv_data = f.read()
#         csv_rows = csv_data.splitlines()
#         csv_values = list(row.split(',') for row in csv_rows)
#         path = LineString(csv_values)
#         paths.append(path)
#
#     shutil.rmtree(temp_dir)
#
#     return MultiLineString(paths)


from shapely.geometry import Polygon, MultiPolygon, LineString, MultiLineString, Point
import subprocess
import tempfile
from tempfile import NamedTemporaryFile
import pathlib
import platform
import os
import requests
import shutil
import logging
import time


def plan_route(fly_zone: Polygon, start_pos: Point, end_pos: Point, sweeping_width: float = 100) -> MultiLineString:
    """Plans an UAV route given a single flyzone. Returns the route calculated."""
    logger = logging.getLogger(__name__)
    uav_count = 1

    # We first need to retrieve where the EAMCPP executable is located
    cpp_path = pathlib.Path(__file__).parent.resolve()
    exe_folder = cpp_path.parent.parent.joinpath("cache")
    if not os.path.exists(exe_folder):
        os.makedirs(exe_folder)

    template = open(cpp_path.joinpath("mcpp_config_template.yaml")).read()
    system = platform.system()
    match system:
        case "Windows":
            executable_path = exe_folder.joinpath("eamcpp.exe")
            if not os.path.exists(executable_path):
                # Download from GitHub releases if not present
                logger.info("Downloading EAMCPP for Windows...")
                download_link = "https://github.com/aleokdev/EnergyAwareMCPP/releases/latest/download/eamcpp_windows.exe"
                response = requests.get(download_link, stream=True)
                with open(executable_path, "wb") as handle:
                    for data in response.iter_content():
                        handle.write(data)

        case "Linux":
            executable_path = exe_folder.joinpath("eamcpp")
            if not os.path.exists(executable_path):
                # Download from GitHub releases if not present
                logger.info("Downloading EAMCPP for Linux...")
                download_link = "https://github.com/aleokdev/EnergyAwareMCPP/releases/latest/download/eamcpp_linux"
                response = requests.get(download_link, stream=True)
                with open(executable_path, "wb") as handle:
                    for data in response.iter_content():
                        handle.write(data)
                os.chmod(executable_path, 0o755)

        case _:
            raise NotImplementedError("EAMCPP is not compiled for your '{}' system".format(system))

    # Verify the executable works
    if not os.path.exists(executable_path):
        logger.error(f"EAMCPP executable not found at {executable_path}")
        return python_fallback_route(fly_zone, start_pos, end_pos, sweeping_width)

    # Now we create a temp directory to hold all the results
    temp_dir = tempfile.mkdtemp(prefix="eamcpp")
    logger.debug(f"Created temp directory: {temp_dir}")

    try:
        # Create a CSV file with the area given
        fly_zone_file = NamedTemporaryFile("w", delete=False, dir=temp_dir, suffix=".csv")
        fly_zone_str = ""
        for (x, y) in fly_zone.exterior.coords:
            fly_zone_str += f"{x},{y}\n"
        fly_zone_file.write(fly_zone_str)
        fly_zone_file.close()
        logger.debug(f"Created fly zone file: {fly_zone_file.name}")

        no_fly_zones_fnames = []
        for i, hole in enumerate(fly_zone.interiors):
            no_fly_zone_file = NamedTemporaryFile("w", delete=False, dir=temp_dir, suffix=f"_hole_{i}.csv")
            fly_zone_str = ""
            for (x, y) in hole.coords:
                fly_zone_str += f"{x},{y}\n"
            no_fly_zone_file.write(fly_zone_str)
            no_fly_zones_fnames.append(no_fly_zone_file.name)
            no_fly_zone_file.close()
            logger.debug(f"Created no-fly zone file: {no_fly_zone_file.name}")

        # Also create a config file from the template
        config = template.format(
            fly_zone_filename='"' + fly_zone_file.name.replace('\\', '\\\\') + '"',
            no_fly_zones_filenames=no_fly_zones_fnames,
            uav_count=uav_count,
            start_x=start_pos.x,
            start_y=start_pos.y,
            end_x=end_pos.x,
            end_y=end_pos.y,
            sweeping_width=sweeping_width
        )

        config_file = NamedTemporaryFile("w", delete=False, dir=temp_dir, suffix=".yaml")
        config_file.write(config)
        config_file.close()
        logger.debug(f"Created config file: {config_file.name}")

        # Feed everything to the EAMCPP algorithm with timeout
        logger.info(f"Running EAMCPP with sweeping width: {sweeping_width}")
        process = subprocess.Popen(
            [str(executable_path), config_file.name],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=temp_dir,
            text=True
        )

        # Capture output for debugging
        stdout_lines = []
        stderr_lines = []

        try:
            # Wait for process to complete with timeout
            stdout, stderr = process.communicate(timeout=30)  # 30 second timeout

            if stdout:
                stdout_lines = stdout.split('\n')
                for line in stdout_lines:
                    if line.strip():
                        logger.debug(f"EAMCPP stdout: {line}")

            if stderr:
                stderr_lines = stderr.split('\n')
                for line in stderr_lines:
                    if line.strip():
                        logger.warning(f"EAMCPP stderr: {line}")

        except subprocess.TimeoutExpired:
            logger.error("EAMCPP process timed out after 30 seconds")
            process.kill()
            stdout, stderr = process.communicate()
            return python_fallback_route(fly_zone, start_pos, end_pos, sweeping_width)

        # Check return code
        if process.returncode != 0:
            logger.error(f"EAMCPP failed with return code: {process.returncode}")
            logger.error(f"STDERR: {stderr}")
            return python_fallback_route(fly_zone, start_pos, end_pos, sweeping_width)

        # Extract the routes given with retry logic
        paths = []
        max_retries = 3

        for path_i in range(uav_count):
            path_file = pathlib.Path(temp_dir).joinpath(f"path_{path_i}.csv")

            # Retry logic in case file isn't immediately available
            for attempt in range(max_retries):
                if path_file.exists():
                    try:
                        with open(path_file) as f:
                            csv_data = f.read()
                        csv_rows = csv_data.splitlines()
                        if not csv_rows:
                            logger.warning(f"Empty path file: {path_file}")
                            continue

                        csv_values = [list(map(float, row.split(','))) for row in csv_rows if row.strip()]
                        if len(csv_values) < 2:
                            logger.warning(f"Path file has insufficient points: {path_file}")
                            continue

                        path = LineString(csv_values)
                        paths.append(path)
                        logger.info(f"Successfully loaded path {path_i} with {len(csv_values)} points")
                        break

                    except Exception as e:
                        logger.error(f"Error reading path file {path_file}: {e}")
                        if attempt == max_retries - 1:
                            break
                        time.sleep(1)  # Wait before retry
                else:
                    logger.warning(f"Path file not found: {path_file} (attempt {attempt + 1}/{max_retries})")
                    if attempt == max_retries - 1:
                        break
                    time.sleep(1)  # Wait before retry

        if not paths:
            logger.error("No paths were generated by EAMCPP, using fallback")
            return python_fallback_route(fly_zone, start_pos, end_pos, sweeping_width)

        logger.info(f"Successfully generated {len(paths)} paths")
        return MultiLineString(paths)

    except Exception as e:
        logger.error(f"Unexpected error in plan_route: {e}")
        return python_fallback_route(fly_zone, start_pos, end_pos, sweeping_width)

    finally:
        # Always clean up temp directory
        try:
            shutil.rmtree(temp_dir)
            logger.debug(f"Cleaned up temp directory: {temp_dir}")
        except Exception as e:
            logger.warning(f"Failed to clean up temp directory {temp_dir}: {e}")


def python_fallback_route(fly_zone: Polygon, start_pos: Point, end_pos: Point,
                          sweeping_width: float) -> MultiLineString:
    """Python fallback route planner when EAMCPP fails"""
    logger = logging.getLogger(__name__)
    logger.info("Using Python fallback route planner")

    try:
        # Simple boustrophedon (lawnmower) pattern as fallback
        minx, miny, maxx, maxy = fly_zone.bounds

        # Adjust sweeping width if too large
        area_width = maxx - minx
        area_height = maxy - miny
        if sweeping_width > min(area_width, area_height) / 2:
            sweeping_width = min(area_width, area_height) / 4
            logger.info(f"Adjusted sweeping width to: {sweeping_width}")

        paths = []
        current_y = miny + sweeping_width / 2

        # Generate parallel lines
        line_coords = []
        direction = 1  # 1 for left-to-right, -1 for right-to-left

        while current_y <= maxy:
            if direction == 1:
                # Left to right
                line = LineString([(minx, current_y), (maxx, current_y)])
            else:
                # Right to left
                line = LineString([(maxx, current_y), (minx, current_y)])

            # Clip line to polygon and add to path
            clipped_line = line.intersection(fly_zone)
            if not clipped_line.is_empty:
                if hasattr(clipped_line, 'coords'):
                    line_coords.extend(list(clipped_line.coords))
                elif hasattr(clipped_line, 'geoms'):  # MultiLineString
                    for geom in clipped_line.geoms:
                        line_coords.extend(list(geom.coords))

            current_y += sweeping_width
            direction *= -1  # Reverse direction

        if line_coords:
            # Create a continuous path
            path = LineString(line_coords)
            paths.append(path)
            logger.info(f"Fallback generated path with {len(line_coords)} points")
        else:
            # Ultimate fallback: straight line from start to end
            path = LineString([start_pos, end_pos])
            paths.append(path)
            logger.warning("Using straight line as ultimate fallback")

        return MultiLineString(paths)

    except Exception as e:
        logger.error(f"Python fallback also failed: {e}")
        # Last resort: simple straight line
        return MultiLineString([LineString([start_pos, end_pos])])