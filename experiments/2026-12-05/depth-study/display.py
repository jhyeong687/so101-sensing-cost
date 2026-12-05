"""Display-only treatment of sparse forward registration."""
import numpy as np


def display_depth(z):
    """For display only, fill isolated raster holes flanked by agreeing depths."""
    out = z.copy()
    for axis in (0,1):
        left = np.roll(out,1,axis)
        right = np.roll(out,-1,axis)
        valid = ~np.isfinite(out) & np.isfinite(left) & np.isfinite(right) & (np.abs(left-right) < .001)
        if axis==0:
            valid[[0,-1],:] = False
        else:
            valid[:,[0,-1]] = False
        out[valid] = .5*(left[valid]+right[valid])
    return out
