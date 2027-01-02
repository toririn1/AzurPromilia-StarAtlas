"""Conservative layout evidence for the observed Korean settings screen.

Uses the already available downsampled green plane. Unknown layouts remain
unknown. No OCR, templates, additional capture or persistent image data.
"""
from functools import lru_cache
import numpy as np


@lru_cache(maxsize=8)
def _sample_axes(height, width):
    # Restrict the layout to the central 16:9 game area on ultrawide displays.
    span=min(width, height*16/9)
    left=(width-span)/2
    return (np.clip((np.arange(90)+.5)*height/90,0,height-1).astype(int),
            np.clip(left+(np.arange(160)+.5)*span/160,0,width-1).astype(int))


def _green_sample(image):
    if not isinstance(image,np.ndarray) or image.dtype!=np.uint8:
        return None
    if image.ndim==3 and image.shape[2]>=3:
        green=image[:,:,1]
    elif image.ndim==2:
        green=image
    else:
        return None
    h,w=green.shape
    if h<90 or w<160 or not 1.5<=w/h<=2.5:
        return None
    return green[np.ix_(*_sample_axes(h,w))]

def _settings(g):
    # Two broad dark section headers, a light controls body, and the two
    # separated dark action buttons below it must all be present.
    dark=g[:,27:133]<110
    bars=(dark.mean(axis=1)>.75)
    if not (bars[10:19].any() and bars[54:68].any()):
        return False
    if np.median(g[21:53,32:128])<145:
        return False
    left=(g[69:77,25:44]<110).mean(axis=1)
    right=(g[69:77,116:136]<110).mean(axis=1)
    return bool(np.any((left>.65)&(right>.65)))

def settings_layout(image):
    g=_green_sample(image)
    return g is not None and _settings(g)

def _hq(g):
    return (np.mean(g[7:9,2:18]<105)>.80
            and np.mean(g[7:9,147:158]<65)>.85
            and np.mean(g[10:13,4:18]>180)>.72
            and np.mean(g[15:18,4:18]>180)>.72
            and np.mean(g[19:24,2:10]<100)>.80
            and np.mean(g[21:69,146:150]<105)>.65
            and np.mean(g[25:65,50:115]>180)>.65)

def _shop(g):
    return (np.mean(g[7:9,2:18]>180)>.85
            and np.mean(g[7:9,147:158]>180)>.85
            and np.mean(g[10:70,1:4]>180)>.80
            and np.mean(g[15:60,7:15]<115)>.50
            and np.mean(g[15:36,25:147]>180)>.62
            and np.mean(g[38:43,25:147]<95)>.52
            and np.mean(g[68:73,25:147]<95)>.52)

def nonplay_layout(image):
    """One bounded green sample, three specific positive layout predicates."""
    g=_green_sample(image)
    if g is None:return None
    if _settings(g):return "settings"
    if _hq(g):return "housing_hq"
    if _shop(g):return "housing_shop"
    return None
