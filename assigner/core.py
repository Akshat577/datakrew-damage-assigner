"""Core validation and damage-to-part assignment logic."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from shapely.geometry.base import BaseGeometry

from .geometry import GeometryError, geometry_iou, mask_to_geometry, polygon_to_geometry

DAMAGE_TYPES = frozenset({
    "broken_glass",
    "flat_tyre",
    "broken_lamp",
    "dent",
    "scratch",
    "crack",
})

_SNAKE_CASE_RE = re.compile(r"^[a-z][a-z0-9_]*$")

# Preferred vs. incompatible part tokens for damage types with strong physical priors.
_SPECIALIZED_RULES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "broken_glass": (
        ("windshield", "window", "glass", "sunroof", "mirror"),
        ("tyre", "tire", "wheel", "bumper", "grille"),
    ),
    "flat_tyre": (
        ("tyre", "tire", "wheel"),
        ("glass", "windshield", "window", "light", "lamp", "hood", "roof", "door"),
    ),
    "broken_lamp": (
        ("light", "lamp", "headlight", "taillight", "indicator", "fog"),
        ("tyre", "tire", "wheel", "windshield", "window"),
    ),
    "dent": (
        ("bumper", "door", "fender", "hood", "trunk", "tailgate", "roof", "quarter", "pillar", "panel", "sill"),
        ("windshield", "window", "glass", "tyre", "tire"),
    ),
}


class ValidationError(ValueError):
    """Raised when an input photo JSON violates the required schema."""


@dataclass
class ParsedItem:
    """Unified internal representation for a damage or car part outline."""

    item_id: str
    label: str
    score: float
    geom: BaseGeometry
    cell_area: float


def _validate_score(score: Any, item_id: str) -> float:
    if isinstance(score, bool) or not isinstance(score, (int, float)):
        raise ValidationError(f"{item_id}: score must be a number in [0, 1]")
    val = float(score)
    if not math.isfinite(val) or not (0.0 <= val <= 1.0):
        raise ValidationError(f"{item_id}: score {val} outside [0, 1]")
    return val


def _parse_outline(
    raw: dict[str, Any], width: float, height: float, item_id: str
) -> tuple[BaseGeometry, float, list[str]]:
    has_poly = "polygon" in raw and raw["polygon"] is not None
    has_mask = "mask" in raw and raw["mask"] is not None
    if has_poly == has_mask:
        raise ValidationError(f"{item_id}: must specify exactly one of 'polygon' or 'mask'")
    try:
        if has_poly:
            geom, warns = polygon_to_geometry(raw["polygon"], width, height, item_id)
            return geom, 0.0, warns
        geom, cell_area = mask_to_geometry(raw["mask"], width, height, item_id)
        return geom, cell_area, []
    except GeometryError as exc:
        raise ValidationError(str(exc)) from exc


def load_photo_input(path: str | Path) -> dict[str, Any]:
    """Load and validate a single photo JSON file."""
    p = Path(path)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValidationError(f"{p}: failed to read JSON ({exc})") from exc

    if not isinstance(data, dict):
        raise ValidationError(f"{p}: top-level JSON must be an object")
    for req in ("image_id", "car_id", "width", "height", "damages", "parts"):
        if req not in data:
            raise ValidationError(f"{p}: missing required field '{req}'")
    for key in ("image_id", "car_id"):
        if not isinstance(data[key], str) or not data[key].strip():
            raise ValidationError(f"{p}: '{key}' must be a non-empty string")
    for dim in ("width", "height"):
        val = data[dim]
        if isinstance(val, bool) or not isinstance(val, (int, float)) or val <= 0:
            raise ValidationError(f"{p}: '{dim}' must be > 0")
    if not isinstance(data["damages"], list) or not isinstance(data["parts"], list):
        raise ValidationError(f"{p}: 'damages' and 'parts' must be lists")
    return data


def _parse_items(
    raw_items: list[dict[str, Any]],
    kind: str,
    width: float,
    height: float,
    min_score: float,
    warnings: list[str],
) -> list[ParsedItem]:
    parsed: list[ParsedItem] = []
    for idx, raw in enumerate(raw_items):
        if not isinstance(raw, dict):
            raise ValidationError(f"{kind}[{idx}]: item must be an object")
        item_id = raw.get("id")
        if not isinstance(item_id, str) or not item_id.strip():
            raise ValidationError(f"{kind}[{idx}]: missing valid 'id'")

        if kind == "damages":
            label = raw.get("type")
            if label not in DAMAGE_TYPES:
                raise ValidationError(f"{item_id}: unknown damage type {label!r}")
        else:
            label = raw.get("name")
            if not isinstance(label, str) or not _SNAKE_CASE_RE.match(label):
                raise ValidationError(f"{item_id}: part name must be snake_case, got {label!r}")

        score = _validate_score(raw.get("score"), item_id)
        geom, cell_area, outline_warns = _parse_outline(raw, width, height, item_id)
        warnings.extend(outline_warns)

        if score < min_score:
            warnings.append(f"dropped_low_score_{kind[:-1]}:{item_id}")
            continue
        if geom.is_empty or geom.area <= 1.0:
            warnings.append(f"dropped_empty_geometry:{item_id}")
            continue
        parsed.append(ParsedItem(item_id, label, score, geom, cell_area))
    return parsed


def _deduplicate_parts(parts: list[ParsedItem], warnings: list[str]) -> list[ParsedItem]:
    """Suppress duplicate overlapping predictions sharing the same part name."""
    kept: list[ParsedItem] = []
    for cand in sorted(parts, key=lambda p: p.score, reverse=True):
        dup = next(
            (e for e in kept if e.label == cand.label and geometry_iou(e.geom, cand.geom) > 0.5),
            None,
        )
        if dup is not None:
            warnings.append(f"deduplicated_part:{cand.item_id}->{dup.item_id}")
        else:
            kept.append(cand)
    return kept


def _semantic_factor(damage_type: str, part_name: str) -> float:
    """Compatibility multiplier in (0, 1] for a damage-type / part-name pair."""
    if damage_type not in _SPECIALIZED_RULES:
        return 1.0
    preferred, incompatible = _SPECIALIZED_RULES[damage_type]
    if any(tok in part_name for tok in preferred):
        return 1.0
    if any(tok in part_name for tok in incompatible):
        return 0.15
    return 0.65


def _finding_record(
    dmg: ParsedItem, selected: list[dict[str, Any]], notes: list[str]
) -> tuple[dict[str, Any], list[str]]:
    if not selected:
        return {
            "damage_id": dmg.item_id,
            "damage_type": dmg.label,
            "damage_score": round(dmg.score, 4),
            "status": "unassigned",
            "assigned_parts": [],
            "notes": notes,
        }, []

    if all(s["sem"] < 0.5 for s in selected):
        notes.append("semantic_mismatch_fallback")
    assigned_parts = [
        {
            "part_id": s["part"].item_id,
            "part_name": s["part"].label,
            "part_score": round(s["part"].score, 4),
            "confidence": round(s["conf"], 4),
            "overlap_ratio": round(s["dmg_share"], 4),
            "distance_px": round(s["dist"], 2),
            "assignment_method": s["method"],
        }
        for s in selected
    ]
    return {
        "damage_id": dmg.item_id,
        "damage_type": dmg.label,
        "damage_score": round(dmg.score, 4),
        "status": "assigned",
        "assigned_parts": assigned_parts,
        "notes": notes,
    }, [p["part_name"] for p in assigned_parts]


def _assign_single_damage(
    dmg: ParsedItem,
    parts: list[ParsedItem],
    max_snap_px: float,
    min_secondary_share: float,
) -> tuple[dict[str, Any], list[str]]:
    """Assign one damage to zero, one, or multiple parts using overlap + hard-case rules."""
    if not parts:
        return _finding_record(dmg, [], ["no_valid_parts_detected"])

    notes: list[str] = []
    # Ignore 1-pixel or half-mask-cell quantization slivers along panel boundaries.
    min_sliver_area = max(4.0, 0.5 * dmg.cell_area)
    candidates: list[dict[str, Any]] = []

    for part in parts:
        inter_geom = dmg.geom.intersection(part.geom)
        inter_area = float(inter_geom.area)
        if inter_area <= min_sliver_area:
            continue
        dmg_share = inter_area / dmg.geom.area
        part_share = inter_area / part.geom.area
        sem = _semantic_factor(dmg.label, part.label)
        # Favor nested/smaller parts when two overlapping parts cover the same damage.
        specificity = 0.85 + 0.15 * min(1.0, part_share * 2.0)
        rank_score = dmg_share * part.score * sem * specificity
        conf = max(0.0, min(1.0, dmg.score * part.score * (0.4 + 0.6 * dmg_share) * sem))
        candidates.append({
            "part": part,
            "inter_geom": inter_geom,
            "dmg_share": dmg_share,
            "sem": sem,
            "rank_score": rank_score,
            "conf": conf,
            "method": "overlap",
            "dist": 0.0,
        })

    if candidates:
        candidates.sort(key=lambda c: c["rank_score"], reverse=True)
        selected = [candidates[0]]
        covered = candidates[0]["inter_geom"]
        for cand in candidates[1:]:
            # Marginal uncovered share prevents nested parent parts (e.g. bumper around lamp)
            # and minor boundary bleed from polluting multi-part assignments.
            marginal_share = float(cand["inter_geom"].difference(covered).area) / dmg.geom.area
            if marginal_share >= min_secondary_share and cand["sem"] >= 0.5:
                selected.append(cand)
                covered = covered.union(cand["inter_geom"])
            else:
                notes.append(f"suppressed_overlap:{cand['part'].item_id}")
        return _finding_record(dmg, selected, notes)

    best_snap: dict[str, Any] | None = None
    for part in parts:
        dist = float(dmg.geom.distance(part.geom))
        if dist > max_snap_px:
            continue
        sem = _semantic_factor(dmg.label, part.label)
        decay = math.exp(-dist / (0.5 * max_snap_px))
        rank_score = decay * part.score * sem
        conf = max(0.0, min(1.0, dmg.score * part.score * decay * sem * 0.75))
        if best_snap is None or rank_score > best_snap["rank_score"]:
            best_snap = {
                "part": part,
                "dmg_share": 0.0,
                "sem": sem,
                "rank_score": rank_score,
                "conf": conf,
                "method": "proximity_snap",
                "dist": dist,
            }

    if best_snap is not None:
        notes.append("proximity_snap_zero_overlap")
        return _finding_record(dmg, [best_snap], notes)

    notes.append("unassigned_beyond_snap_threshold")
    return _finding_record(dmg, [], notes)


def assign_photo(
    data: dict[str, Any],
    *,
    min_score: float = 0.20,
    min_secondary_share: float = 0.15,
) -> dict[str, Any]:
    """Produce a structured damage report for one validated photo dict."""
    width, height = float(data["width"]), float(data["height"])
    warnings: list[str] = []

    damages = _parse_items(data["damages"], "damages", width, height, min_score, warnings)
    raw_parts = _parse_items(data["parts"], "parts", width, height, min_score, warnings)
    parts = _deduplicate_parts(raw_parts, warnings)
    max_snap_px = max(12.0, 0.02 * math.hypot(width, height))

    findings: list[dict[str, Any]] = []
    unassigned_ids: list[str] = []
    part_summary_sets: dict[str, set[str]] = {}

    for dmg in damages:
        finding, assigned_names = _assign_single_damage(
            dmg, parts, max_snap_px=max_snap_px, min_secondary_share=min_secondary_share
        )
        findings.append(finding)
        if finding["status"] == "unassigned":
            unassigned_ids.append(dmg.item_id)
            warnings.append(f"unassigned_damage:{dmg.item_id}")
        for pname in assigned_names:
            part_summary_sets.setdefault(pname, set()).add(dmg.label)

    return {
        "image_id": data["image_id"],
        "car_id": data["car_id"],
        "width": data["width"],
        "height": data["height"],
        "findings": findings,
        "unassigned_damages": unassigned_ids,
        "part_summary": {k: sorted(v) for k, v in sorted(part_summary_sets.items())},
        "warnings": warnings,
    }


def assign_files(
    paths: list[str | Path],
    *,
    min_score: float = 0.20,
    min_secondary_share: float = 0.15,
) -> dict[str, Any]:
    """Process one or more photo JSON files into a single consolidated report."""
    reports = [
        assign_photo(load_photo_input(p), min_score=min_score, min_secondary_share=min_secondary_share)
        for p in paths
    ]
    total_damages = sum(len(r["findings"]) for r in reports)
    unassigned = sum(len(r["unassigned_damages"]) for r in reports)
    return {
        "schema_version": "1.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "summary": {
            "total_photos": len(reports),
            "total_damages": total_damages,
            "assigned_damages": total_damages - unassigned,
            "unassigned_damages": unassigned,
            "warnings_count": sum(len(r["warnings"]) for r in reports),
        },
        "photos": reports,
    }
