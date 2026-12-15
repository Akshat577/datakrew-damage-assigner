# Datakrew Damage-to-Part Assigner

A clean, lightweight Python package and evaluation suite that maps upstream 2D vehicle damage and car-part outlines (`polygon` or low-resolution RLE `mask`) into structured per-photo damage reports, paired with a 5-photo real-world ground-truth set and stress-test benchmark.

## Repository Structure

```text
assigner/                  # Core Python package (~400 non-blank lines)
  __init__.py              # Public exports
  __main__.py              # `python -m assigner` entrypoint
  cli.py                   # CLI runner
  core.py                  # Schema validation, hard-case rules, report builder
  geometry.py              # Polygon repair/clipping & RLE mask-to-Shapely conversion
photos/                    # Part 2b ground-truth input JSONs (only input JSONs at root)
  images/                  # 5 real-world damaged car photos (Wikimedia Commons)
  car01_front_bumper.json  # ... through car05_windshield_crack.json
  unclear_cases.md         # Photo sources and 10 documented unclear-case decisions
ground_truth/
  expected_reports.json    # Human-expert expected reports for the 5 photos
scripts/
  stress_test.py           # Part 2c corruption benchmark & Part 1 metric scorer
stress_test/
  results.md               # Summary table + conclusions
  stress_test_chart.png    # Visual comparison across corruption scenarios
tests/
  test_assigner.py         # Hand-made tests for 3 hard cases + validation/CLI tests
part1_memo.md              # Part 1 problem framing memo (<= 1.5 pages)
part2d_vision_answers.md   # Part 2d vision answers (<= 150 words each)
decision_log.md            # Engineering choices and next improvements
```

## Quickstart

**Requirements:** Python 3.10+, `numpy`, `shapely` (plus `pytest` and `matplotlib` for tests and stress-test charts).

Run the assigner end-to-end on the Part 2b dataset:

```bash
python -m assigner photos/*.json --out report.json
```

Optional CLI flags:
- `--min-score 0.20` — minimum detection score threshold (drops lower-score noise with a warning).
- `--min-secondary-share 0.15` — minimum marginal uncovered damage share required to assign a secondary part.

Run unit tests:

```bash
pytest -v
```

Run the Part 2c stress-test benchmark (regenerates `stress_test/results.md`, `stress_test/results.json`, and `stress_test/stress_test_chart.png`):

```bash
PYTHONPATH=. python scripts/stress_test.py
```

---

## Output Report Schema (`report.json`)

```json
{
  "schema_version": "1.0",
  "generated_at": "2026-12-14T12:00:00+00:00",
  "summary": {
    "total_photos": 5,
    "total_damages": 15,
    "assigned_damages": 15,
    "unassigned_damages": 0,
    "warnings_count": 0
  },
  "photos": [
    {
      "image_id": "car01_front_bumper",
      "car_id": "car01",
      "width": 1280,
      "height": 960,
      "findings": [
        {
          "damage_id": "d1",
          "damage_type": "dent",
          "damage_score": 1.0,
          "status": "assigned",
          "assigned_parts": [
            {
              "part_id": "p1",
              "part_name": "front_bumper",
              "part_score": 1.0,
              "confidence": 0.9969,
              "overlap_ratio": 0.9949,
              "distance_px": 0.0,
              "assignment_method": "overlap"
            }
          ],
          "notes": []
        }
      ],
      "unassigned_damages": [],
      "part_summary": {
        "front_bumper": ["crack", "dent"],
        "front_grille": ["crack"],
        "hood": ["dent"]
      },
      "warnings": []
    }
  ]
}
```

- **`findings[]`**: One record per validated damage (`status` is `"assigned"` or `"unassigned"`). Each entry in `assigned_parts[]` records `confidence` in `[0, 1]`, `overlap_ratio` (`intersection_area / damage_area`), `distance_px` (`0.0` for overlaps, Euclidean gap for proximity snaps), and `assignment_method` (`"overlap"` or `"proximity_snap"`).
- **`part_summary`**: `{part_name: [sorted unique damage_types]}` for quick panel-level repair routing.
- **`warnings[]`**: Non-fatal repairs/filtering events (`repaired_self_intersecting_polygon`, `clipped_out_of_bounds`, `deduplicated_part`, `dropped_low_score_*`, `unassigned_damage`).

---

## Canonical Part & Damage Names

**Damage types (fixed):** `broken_glass`, `flat_tyre`, `broken_lamp`, `dent`, `scratch`, `crack`.

**Part names (`snake_case`, car's own left/right from the driver's seat):**
- Front: `front_bumper`, `front_grille`, `hood`, `windshield`, `cowl_panel`, `front_left_light`, `front_right_light`, `front_left_fender`, `front_right_fender`
- Sides & Wheels: `front_left_door`, `front_right_door`, `rear_left_door`, `rear_right_door`, `front_left_window`, `front_right_window`, `front_left_mirror`, `front_right_mirror`, `rear_left_quarter_panel`, `rear_right_quarter_panel`, `front_left_tyre`, `rear_left_tyre`
- Rear: `rear_bumper`, `trunk_lid`, `rear_left_light`, `rear_right_light`

---

## Validation, Hard-Case Rules & Limitations

**Input validation choices (`assigner/core.py`, `assigner/geometry.py`):**
- *Fail fast (`ValidationError`)* on malformed JSON, missing top-level fields, non-positive image dimensions, unknown damage classes, non-`snake_case` part names, scores outside `[0, 1]`, or RLE `counts` whose sum does not equal `height * width`.
- *Repair/filter with warnings* for self-intersecting polygons (`shapely.make_valid`), slight out-of-bounds coordinates (clipped to `[0, width] × [0, height]`), low-score detections (`< min_score`), and degenerate empty outlines.

**Hard cases handled:**
1. **Cross-panel damage vs. boundary bleed / nested parts:** Secondary parts are added only if they cover `>= 15%` of the damage *not already covered* by higher-ranked parts (marginal coverage rule), after ignoring quantization slivers (`<= max(4 px², 0.5 * mask_cell_area)`).
2. **Near-miss gaps vs. background false positives:** Zero-overlap damages snap to the closest compatible part within `max(12 px, 0.02 * image_diagonal)` with exponential distance decay; anything farther remains `unassigned`.
3. **Nested/overlapping parts & semantic priors:** Part-coverage specificity plus damage-to-part semantic weights (`broken_glass -> window/windshield/mirror`, `broken_lamp -> light/lamp`, `flat_tyre -> tyre/wheel`) prevent a coarse `front_bumper` polygon from stealing a `broken_lamp` inside `front_left_light`.
4. **Duplicate same-name part detections:** Overlapping predictions (`IoU > 0.5`) sharing the same `name` are deduplicated before assignment.

**What this approach still cannot handle:**
- Completely missing sub-part detections (if `rear_left_light` is dropped, a `broken_lamp` can only fall back to an adjacent panel or stay `unassigned`).
- Upstream left/right or front/rear mislabeling (e.g., swapping `front_left_tyre` vs. `rear_left_tyre`).
- Background-vehicle damages that happen to sit inside a foreground car part's 2D bounding polygon (requires car-instance segmentation).
- Cross-photo damage deduplication across multiple views of the same `car_id`.

---

## **AI Tools Disclosure**

I independently led and completed the majority of the implementation and problem-solving, using **Antigravity (Gemini 4 Hydrogen)** as an AI-assisted development tool to improve productivity and streamline specific tasks. My work included defining the overall approach, making architectural decisions, implementing the core logic, handling edge cases, and validating the final results.

AI assistance was used for:
- Scaffolding the `assigner` Python package structure and suggesting implementation improvements.
- Assisting with the implementation and unit testing of vectorized RLE-to-Shapely geometry conversion.
- Supporting the development of the Part 2c corruption stress-test runner and matplotlib visualizations.
- Generating pixel coordinate grid overlays to assist my manual verification of the five Wikimedia Commons ground-truth annotations.
- Reviewing, refining, and tightening the Markdown documentation.

**All key technical decisions, implementation logic, hard-case handling, ground-truth annotations, and final deliverables were reviewed, tested, and verified by me against the original images and actual test outputs.** AI was used as a supporting assistant, while I retained ownership of the technical direction, implementation, validation, and final results.
