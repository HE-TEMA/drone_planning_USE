# fireflies
UAV path planner for search & rescue

## For the TEMA hackathon
Build image with:
```
docker build -t fireflies_tema .
```

Run with:

The docker image is exposed to PORT 8080
```
docker run --rm --network host --env-file=tema_env_file fireflies_tema
```
setting environment variables in a file called `tema_env_file` in the project root directory.
Needed environment variables are printed if they are not given. 


## Basic Usage
A problem instance can be defined using the `Problem` class from the `solver` module. Input data must be loaded using the `define_problem` method.

It requieres a bounding box given by a tuple of two points in [EPSG:3035](https://epsg.io/3035) coordinates, the number of UAVs (non-functional), the PDF (Probability Density Function) of the position of the target
as a [NumPy array](https://numpy.org/doc/stable/user/absolute_beginners.html#what-is-an-array) and the symbolic detection law (an example is available at main.py). If the elevation dataset is not available, `define_problem` can be called using the kwarg
`dS = dx * dy * np.ones(pdf.shape)` to consider a perfectly plain terrain.

Once all the data is loaded, the problem can be solved using the `iterate` method. This function requires
the amount of available search effort as an input. Once finished, `sigma` can be obtained using the `get_sigma` method as a NumPy array.

## Coordinate transformations
Coordinate transformations can be done using the functions at the `enviromment` module or using `rasterio` or `pyproj`.
