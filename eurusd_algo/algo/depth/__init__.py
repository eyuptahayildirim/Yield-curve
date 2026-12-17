"""GS market depth ekranını (API'siz) görüntüden okuma."""
from .reader import DepthLayout, DepthSnapshot, calibrate, read_depth

__all__ = ["DepthLayout", "DepthSnapshot", "calibrate", "read_depth"]
