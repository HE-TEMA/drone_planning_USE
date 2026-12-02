import numpy as np
from itertools import combinations
from modules.auxf import integrate
from scipy.ndimage import convolve
import logging

logger = logging.getLogger()

def compute_p_n(pdfs: dict[str, np.ndarray], dS: np.ndarray) -> list[np.ndarray]:

    p_n = []

    # Compute p_n
    targets = list(pdfs.keys())
    for n in range(len(pdfs)+1):
        # Compute all subsets of size "n"
        subsets = combinations(targets, n)

        nx, ny = dS.shape

        psum = np.zeros((nx, ny))
        for set in subsets:
            pprod = np.ones((nx, ny))
            for target in targets:
                if target in set:
                    pprod *= pdfs[target]*dS
                else: 
                    pprod *= 1-pdfs[target]*dS
    
            psum += pprod

        p_n.append(psum)

    return p_n

def bayesian_update(pdf: np.ndarray, region: np.ndarray, p_D: np.ndarray, dS: np.ndarray) -> np.ndarray:
    """
    It updates via Bayes' Rule the given target P.D.F. using the information gained through the search of a physical region
    with for a seeker with a known detection probabilities given by its detection law and sigma values.

    INPUTS:
        - `pdf`: The target pdf as a 2D NumPy array with shape `(nx, ny)`. Although it doesn't need to be normalized
        it is recommended to avoid non-sensical results. Must be `>= 0`.
        - `region`: A raster of the region given as a binary mask (2D NumPy array with `0` or `1` values). The coordinates of the 
        region are relative to the C-grid corresponding to the given `pdf`. As such, its shape must match `(nx, ny)`.
        - `p_D`: The detection law probabilities given by the sigma distribution. Usually it can be computed as region*(1-exp(-sigma)).
        Its shape must match `(nx, ny)`.
        - `dS`: The surface measure of the C-grid as a NumPy array with shape `(nx, ny)`

    OUTPUTS:
        - `pdf_p`: Updated pdf in the same format as `pdf`.

    REFs: Overleaf.
    """

    # Check pdf positivity.
    if (pdf < 0.0).any():
        raise TypeError(f"The given P.D.F. contains negative values.")
    
    # Check if the input are in the correct shape
    if pdf.shape != region.shape:
        raise TypeError(f"The given region raster has shape {region.shape}. Expected {pdf.shape}.")
    
        # and also if the region is valid. NOT VERY EFFICIENT
    for x in range(pdf.shape[0]):
        for y in range(pdf.shape[1]):
            value = region[x, y]
            if not value in [0, 1]:
                raise TypeError(f"The given region raster is not binary. Faulty value: {value} at ({x}, {y})")
            
            #if ((region-1/2)**2-1/2 != 0).any():
    
    if pdf.shape != p_D.shape:
        raise TypeError(f"The given detection law probabilities have shape {p_D.shape}. Expected {pdf.shape}.")
    
    if pdf.shape != dS.shape:
        raise TypeError(f"The given surface measure has shape {dS.shape}. Expected {pdf.shape}.")
    
    # If all is correct, then continue. Check the pdf normalization and if its not, normalized it
    # and warn the user.

    norm = integrate(pdf, dS)

    if np.abs(norm - 1) >= 1e-6:
        logger.warning("The given P.D.F. is not normalized. Normalizing...")

    pdf_using = pdf / norm
            
    pdf_p = pdf_using # Leave the other regions "intact".

    pdf_p[region.astype(bool)] = (1-p_D[region.astype(bool)])*pdf_using[region.astype(bool)] # Update searched area
    return pdf_p / integrate(pdf_p, dS) # Renormalize it.

def entropy_binpd(p: float) -> float:
    """
    Computes the entropy of a binary random variable probability distribution.

    INPUTS:
        - `p`: The probability of any of the two outcomes of the variable.

    OUTPUTS:
        - `s = - p log p - (1-p) log (1-p)`: The entropy of the given distribution.
    
    """

    if not (type(p) == float or type(p) == int):
        raise TypeError(f"The given probability has type {type(p)}. Expected float.")

    if 0 < p and p < 1: return -p*np.log(p) - (1-p)*np.log(1-p)
    elif 0 == p or p == 1: return 0
    else: raise ValueError(f"The given value of p, {p}, is not a valid probability.")

def compute_entropy_matrix(p_matrix: np.ndarray) -> np.ndarray:
    """
    Given an arbitrarily shaped numpy array, it computes a new array with the same whose components 
    are the entropic values assigned to those on the original array. 

    INPUTS: 
        - `p_matrix`: The probability array. All values must be between `0` and `1` (including both).

    OUTPUT:
        - `s_matrix`: Array with the same shape as p_matrix containing the entropy values.
    """

    if type(p_matrix) != np.ndarray:
        raise TypeError(f"The given probability matrix has type {type(p_matrix)}. Expected {np.ndarray}.")

    not_in_valid_interval = (p_matrix < 0) | (1 < p_matrix) # | is the bitwise OR operator

    if not_in_valid_interval.any():
        raise ValueError("Some of the given values are not valid probabilities.")
    
    # Not Null Entropy
    nne = ~((p_matrix == 0) | (p_matrix == 1)) # ~ is the bitwise NOT operator

    s_matrix = np.zeros(p_matrix.shape)

    # Only compute those with not null entropy values.
    s_matrix[nne] = - p_matrix[nne] * np.log(p_matrix[nne]) - (1 - p_matrix[nne]) * np.log(1 - p_matrix[nne])

    return s_matrix

def compute_M_matrix(s_matrix: np.ndarray, m_mask: np.ndarray):
    """
    It computes the convolution of the entropy matrix with the information mask to 
    obtain the M matrix. It measures the potential amount information that can be
    gathered at a certain location or cell of a grid.

    INPUTS: 
        - `s_matrix`: A valid entropy matrix. Values must be ` 0 <= ` and `<= ln(2)`.
        - `m_mask`: Array that models, as a convolution mask, the detection capabilities of the seeker.
        Values must be ` 0 <= ` and `<= 1`.

    OUTPUT:
        - `M_matrix`: Array that models the amount of potential information that
        can be gathered from a certain cell.
    """

    if ((s_matrix < 0) | (s_matrix > np.log(2))).any():
        raise ValueError("Not a valid Entropy matrix. Values are not between 0 and ln(2)")
    
    if ((m_mask < 0) | (m_mask > 1)).any():
        raise ValueError("Not a valid mask array. Values are not between 0 and 1")

    return convolve(s_matrix, m_mask, mode = "constant", cval = 0.0)

