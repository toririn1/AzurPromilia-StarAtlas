"""Presentation-only sizes, keyed by the existing map filter group IDs."""
MIN_SIZE = 50
MAX_SIZE = 250
PRESETS = (75, 100, 125, 150, 200)

def normalize_sizes(value, groups):
    if not isinstance(value, dict):
        return {}
    return {k: v for k, v in value.items()
            if k in groups and type(v) is int and MIN_SIZE <= v <= MAX_SIZE and v != 100}
