"""Unit tests for validation, RLE mask conversion, CLI, and the 3 key hard cases."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from assigner import ValidationError, assign_photo


def _base_photo(damages: list[dict], parts: list[dict], w: int = 1000, h: int = 800) -> dict:
    return {
        "image_id": "test_img",
        "car_id": "test_car",
        "width": w,
        "height": h,
        "damages": damages,
        "parts": parts,
    }


def _rect(x0: float, y0: float, x1: float, y1: float) -> list[list[float]]:
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


# ---------------------------------------------------------------------------
# Hard Case 1: Cross-panel damage vs. minor boundary bleed
# Why picked: Panel-spanning scratches must list both panels for accurate
# repair estimates, whereas 5% mask bleed across a seam must not double-bill.
# ---------------------------------------------------------------------------
def test_hard_case_1_cross_panel_vs_minor_bleed() -> None:
    parts = [
        {"id": "p1", "name": "front_left_door", "score": 0.95, "polygon": _rect(100, 100, 400, 500)},
        {"id": "p2", "name": "rear_left_door", "score": 0.92, "polygon": _rect(400, 100, 700, 500)},
    ]
    damages = [
        # Spans 60% front door (x=280..400), 40% rear door (x=400..480) -> assign both
        {"id": "d_span", "type": "scratch", "score": 0.88, "polygon": _rect(280, 250, 480, 290)},
        # 94% on front door (x=230..400), 6% bleed onto rear door (x=400..411) -> suppress bleed
        {"id": "d_bleed", "type": "dent", "score": 0.90, "polygon": _rect(230, 320, 411, 380)},
    ]
    report = assign_photo(_base_photo(damages, parts))
    findings = {f["damage_id"]: f for f in report["findings"]}

    span_names = {p["part_name"] for p in findings["d_span"]["assigned_parts"]}
    assert span_names == {"front_left_door", "rear_left_door"}

    bleed_names = [p["part_name"] for p in findings["d_bleed"]["assigned_parts"]]
    assert bleed_names == ["front_left_door"]
    assert any("suppressed_overlap:p2" in n for n in findings["d_bleed"]["notes"])


# ---------------------------------------------------------------------------
# Hard Case 2: Near-miss (zero overlap) vs. distant background false positive
# Why picked: Part detectors often under-segment thin edges leaving a small gap,
# while background reflections/other cars should stay unassigned rather than
# falsely snapping to the nearest panel across the image.
# ---------------------------------------------------------------------------
def test_hard_case_2_near_miss_snap_vs_background_unassigned() -> None:
    parts = [
        {"id": "p1", "name": "front_bumper", "score": 0.94, "polygon": _rect(200, 400, 600, 600)},
    ]
    damages = [
        # 10px above bumper (diagonal = ~1280px, snap threshold ~25.6px) -> snap
        {"id": "d_near", "type": "scratch", "score": 0.85, "polygon": _rect(300, 370, 380, 390)},
        # 250px away from bumper -> remain unassigned
        {"id": "d_bg", "type": "dent", "score": 0.80, "polygon": _rect(50, 50, 120, 110)},
    ]
    report = assign_photo(_base_photo(damages, parts))
    findings = {f["damage_id"]: f for f in report["findings"]}

    assert findings["d_near"]["status"] == "assigned"
    assert findings["d_near"]["assigned_parts"][0]["part_name"] == "front_bumper"
    assert findings["d_near"]["assigned_parts"][0]["assignment_method"] == "proximity_snap"
    assert findings["d_near"]["assigned_parts"][0]["distance_px"] == pytest.approx(10.0)

    assert findings["d_bg"]["status"] == "unassigned"
    assert findings["d_bg"]["assigned_parts"] == []
    assert "d_bg" in report["unassigned_damages"]


# ---------------------------------------------------------------------------
# Hard Case 3: Nested/overlapping parts + semantic affinity (with RLE mask)
# Why picked: Coarse part polygons/masks frequently enclose smaller sub-parts
# (headlight inside bumper, window inside door). Without specificity and
# semantic priors, a broken lamp gets double-assigned to the bumper.
# ---------------------------------------------------------------------------
def test_hard_case_3_nested_parts_and_rle_mask() -> None:
    # 10x10 mask on 1000x800 photo (each cell = 100x80 px).
    # Lamp damage covers rows 3..4, cols 6..7 (4 cells = 2x2 block at x=600..800, y=240..400).
    counts = [
        36, 2,  # row 3: cols 6..7
        8, 2,   # row 4: cols 6..7
        52,     # rows 5..9: 52 zeros (36+2+8+2+52 = 100)
    ]
    parts = [
        {"id": "p_bumper", "name": "front_bumper", "score": 0.96, "polygon": _rect(200, 200, 900, 600)},
        {"id": "p_light", "name": "front_left_light", "score": 0.91, "polygon": _rect(580, 230, 820, 410)},
    ]
    damages = [
        {
            "id": "d_lamp",
            "type": "broken_lamp",
            "score": 0.89,
            "mask": {"height": 10, "width": 10, "counts": counts},
        }
    ]
    report = assign_photo(_base_photo(damages, parts))
    f = report["findings"][0]
    assert [p["part_name"] for p in f["assigned_parts"]] == ["front_left_light"]
    assert f["assigned_parts"][0]["overlap_ratio"] == pytest.approx(1.0)


# ---------------------------------------------------------------------------
# Validation, geometry repair, deduplication, and CLI smoke tests
# ---------------------------------------------------------------------------
def test_polygon_repair_clipping_and_part_dedup() -> None:
    # Bowtie self-intersecting polygon + slightly out-of-bounds part + duplicate part
    bowtie = [[100, 100], [300, 300], [300, 100], [100, 300]]
    parts = [
        {"id": "p1", "name": "hood", "score": 0.95, "polygon": _rect(-20, 50, 400, 400)},
        {"id": "p1_dup", "name": "hood", "score": 0.80, "polygon": _rect(5, 55, 395, 395)},
        {"id": "p_low", "name": "front_bumper", "score": 0.10, "polygon": _rect(50, 50, 200, 200)},
    ]
    damages = [{"id": "d1", "type": "dent", "score": 0.90, "polygon": bowtie}]
    report = assign_photo(_base_photo(damages, parts))

    assert any("repaired_self_intersecting_polygon:d1" in w for w in report["warnings"])
    assert any("clipped_out_of_bounds:p1" in w for w in report["warnings"])
    assert any("deduplicated_part:p1_dup->p1" in w for w in report["warnings"])
    assert any("dropped_low_score_part:p_low" in w for w in report["warnings"])
    assert [p["part_name"] for p in report["findings"][0]["assigned_parts"]] == ["hood"]


def test_validation_rejects_bad_rle_and_unknown_damage_type(tmp_path: Path) -> None:
    from assigner import load_photo_input

    bad_rle = _base_photo(
        damages=[{"id": "d1", "type": "dent", "score": 0.8, "mask": {"height": 4, "width": 4, "counts": [10, 2]}}],
        parts=[],
    )
    with pytest.raises(ValidationError, match="counts sum"):
        assign_photo(bad_rle)

    bad_type = _base_photo(
        damages=[{"id": "d1", "type": "rust", "score": 0.8, "polygon": _rect(10, 10, 50, 50)}],
        parts=[],
    )
    with pytest.raises(ValidationError, match="unknown damage type"):
        assign_photo(bad_type)

    bad_file = tmp_path / "bad.json"
    bad_file.write_text("{not json", encoding="utf-8")
    with pytest.raises(ValidationError):
        load_photo_input(bad_file)


def test_cli_end_to_end(tmp_path: Path) -> None:
    in_file = tmp_path / "photo1.json"
    out_file = tmp_path / "report.json"
    in_file.write_text(
        json.dumps(
            _base_photo(
                damages=[{"id": "d1", "type": "crack", "score": 0.9, "polygon": _rect(120, 120, 200, 200)}],
                parts=[{"id": "p1", "name": "windshield", "score": 0.95, "polygon": _rect(50, 50, 400, 350)}],
            )
        ),
        encoding="utf-8",
    )
    repo_root = Path(__file__).resolve().parent.parent
    proc = subprocess.run(
        [sys.executable, "-m", "assigner", str(in_file), "--out", str(out_file)],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    report = json.loads(out_file.read_text(encoding="utf-8"))
    assert report["summary"]["assigned_damages"] == 1
    assert report["photos"][0]["part_summary"] == {"windshield": ["crack"]}
