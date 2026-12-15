"""Geometry conversion and validation for polygons and low-res RLE masks."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from shapely.geometry import box
from shapely.geometry.base import BaseGeometry
from shapely.geometry.polygon import Polygon
from shapely.ops import unary_union
from shapely.validation import make_valid


class GeometryError(ValueError):
    """Raised when an outline cannot be parsed into valid geometry."""


def _keep_polygonal(geom: BaseGeometry) -> BaseGeometry:
    """Extract only 2D polygonal components from any Shapely geometry."""
    if geom.is_empty:
        return Polygon()
    if geom.geom_type in ("Polygon", "MultiPolygon"):
        return geom
    polys = [
        g for g in getattr(geom, "geoms", [])
        if g.geom_type in ("Polygon", "MultiPolygon") and g.area > 0
    ]
    return unary_union(polys) if polys else Polygon()


def polygon_to_geometry(
    points: Any,
    img_width: float,
    img_height: float,
    item_id: str,
) -> tuple[BaseGeometry, list[str]]:
    """Convert raw [[x, y], ...] coordinates to a clipped, valid Shapely geometry."""
    if not isinstance(points, list) or len(points) < 3:
        raise GeometryError(f"{item_id}: polygon requires at least 3 [x, y] points")

    coords: list[tuple[float, float]] = []
    for pt in points:
        if not isinstance(pt, (list, tuple)) or len(pt) != 2:
            raise GeometryError(f"{item_id}: polygon vertex must be [x, y], got {pt!r}")
        x, y = float(pt[0]), float(pt[1])
        if not (math.isfinite(x) and math.isfinite(y)):
            raise GeometryError(f"{item_id}: non-finite polygon coordinate {pt!r}")
        coords.append((x, y))

    warnings: list[str] = []
    geom: BaseGeometry = Polygon(coords)
    if not geom.is_valid:
        geom = _keep_polygonal(make_valid(geom))
        warnings.append(f"repaired_self_intersecting_polygon:{item_id}")

    canvas = box(0.0, 0.0, float(img_width), float(img_height))
    clipped = _keep_polygonal(geom.intersection(canvas))
    if not geom.is_empty and clipped.area < geom.area - 1e-3:
        warnings.append(f"clipped_out_of_bounds:{item_id}")

    return clipped, warnings


def decode_rle_mask(
    mask_dict: Any,
    item_id: str,
) -> np.ndarray:
    """Decode a row-major RLE mask starting with 0s into a 2D uint8 array."""
    if not isinstance(mask_dict, dict):
        raise GeometryError(f"{item_id}: mask must be an object")

    for key in ("height", "width", "counts"):
        if key not in mask_dict:
            raise GeometryError(f"{item_id}: mask missing '{key}'")

    mh = mask_dict["height"]
    mw = mask_dict["width"]
    counts = mask_dict["counts"]
    if not isinstance(mh, int) or not isinstance(mw, int) or mh <= 0 or mw <= 0:
        raise GeometryError(f"{item_id}: mask height and width must be positive ints")
    if not isinstance(counts, list) or not counts:
        raise GeometryError(f"{item_id}: mask counts must be a non-empty list")

    total = 0
    for c in counts:
        if not isinstance(c, int) or c < 0:
            raise GeometryError(f"{item_id}: mask counts must be non-negative ints, got {c!r}")
        total += c
    if total != mh * mw:
        raise GeometryError(
            f"{item_id}: mask counts sum ({total}) != height * width ({mh * mw})"
        )

    flat = np.zeros(mh * mw, dtype=np.uint8)
    pos = 0
    for idx, run in enumerate(counts):
        if idx % 2 == 1 and run > 0:
            flat[pos : pos + run] = 1
        pos += run
    return flat.reshape((mh, mw))


def mask_to_geometry(
    mask_dict: Any,
    img_width: float,
    img_height: float,
    item_id: str,
) -> tuple[BaseGeometry, float]:
    """Convert an RLE mask stretched to photo dimensions into a Shapely geometry.

    Returns (geometry, single_cell_area_px2) so downstream rules know grid resolution.
    """
    grid = decode_rle_mask(mask_dict, item_id)
    mh, mw = grid.shape
    sx = float(img_width) / float(mw)
    sy = float(img_height) / float(mh)
    cell_area = sx * sy

    boxes: list[BaseGeometry] = []
    for r in range(mh):
        row = grid[r]
        if not np.any(row):
            continue
        # Merge contiguous 1-cells in each row before unioning for speed.
        padded = np.concatenate(([0], row, [0]))
        diffs = np.diff(padded.astype(np.int8))
        starts = np.where(diffs == 1)[0]
        ends = np.where(diffs == -1)[0]
        y0, y1 = r * sy, (r + 1) * sy
        for c0, c1 in zip(starts, ends):
            boxes.append(box(float(c0) * sx, y0, float(c1) * sx, y1))

    if not boxes:
        return Polygon(), cell_area
    return _keep_polygonal(unary_union(boxes)), cell_area


def geometry_iou(a: BaseGeometry, b: BaseGeometry) -> float:
    """Compute intersection-over-union between two polygonal geometries."""
    if a.is_empty or b.is_empty:
        return 0.0
    inter = a.intersection(b).area
    if inter <= 0.0:
        return 0.0
    union = a.area + b.area - inter
    return float(inter / union) if union > 0.0 else 0.0
