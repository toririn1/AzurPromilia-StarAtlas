"""Precision-first clipped-match guard and opt-in scalar diagnostics.

Interior thresholds are unchanged. Real positive rim recall remains
unverified; do not interpret the guard as a universal false-alarm cure.
"""
import math


def proposed_rim_accept(*, clipped: bool, shape_iou: float, color_correlation: float) -> bool:
    """Evaluate raw (not rounded) evidence for a previously matched icon."""
    if not clipped:
        return True
    return (math.isfinite(shape_iou) and math.isfinite(color_correlation)
            and shape_iou >= 0.75 and color_correlation >= 0.82)


MIN_RIM_VISIBLE = .40
MIN_RIM_RECALL = .65
RIM_REJECTIONS = frozenset(("shape", "color", "shape_and_color", "invalid_metrics",
                            "low_visibility", "low_gold_recall"))

def rim_rejection_reason(metrics):
    """A known clipped match must have adequate, finite evidence."""
    try:
        _, _, _, clipped, iou, recall, corr, visible = metrics
        iou, recall, corr, visible = map(float, (iou, recall, corr, visible))
        if (not clipped or not all(math.isfinite(v) for v in (iou, recall, corr, visible))
                or not all(0 <= v <= 1 for v in (iou, recall, visible))
                or not -1. <= corr <= 1.000001):
            return "invalid_metrics"
        if proposed_rim_accept(clipped=True, shape_iou=iou, color_correlation=corr):
            if visible < MIN_RIM_VISIBLE:return "low_visibility"
            if recall < MIN_RIM_RECALL:return "low_gold_recall"
            return None
        if iou < .75 and corr < .82:return "shape_and_color"
        return "shape" if iou < .75 else "color"
    except (TypeError, ValueError, OverflowError):
        return "invalid_metrics"

def shadow_prediction(metrics):
    """Return bounded, JSON-safe evidence for a confirmed match, or None."""
    try:
        _, _, _, clipped, iou, _, corr, visible = metrics
        iou, corr, visible = float(iou), float(corr), float(visible)
        if not all(math.isfinite(v) for v in (iou, corr, visible)):
            return None
        clipped = bool(clipped)
        reason = rim_rejection_reason(metrics) if clipped else None
        return dict(policy="clipped_iou075_corr082_vis040_recall065_v2",
                    would_reject=reason is not None,
                    reason=reason or ("passes" if clipped else "not_clipped"),
                    clipped=clipped, shape_iou=round(iou, 5),
                    color_correlation=round(corr, 5), visible_fraction=round(visible, 5))
    except (TypeError, ValueError, OverflowError):
        return None
