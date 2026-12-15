# Part 1 — Framing the Vehicle Damage Reporting Problem

**Assumptions:** The product serves motor insurance claims triage and rental/fleet return inspections. Photos are captured on smartphones by non-experts (varied angles, distances, lighting), and an upstream vision stack outputs 2D damage and car-part outlines (`polygon` or low-resolution RLE `mask`) with class labels and confidence scores.

---

## 1. Users and Output

**Primary users:**
1. **Insurance Claims Desk Adjusters** — decide within minutes whether a claim qualifies for straight-through cash settlement, needs a body-shop supplement, or looks inconsistent/fraudulent.
2. **Rental / Mobility Fleet Operations Managers** — compare check-out vs. check-in photos to attribute new damage to a specific renter and route the vehicle to either quick cosmetic touch-up or out-of-service mechanical repair.

**Designed Report Output (JSON + rendered summary):**
A photo-level report rolls up into a car-level (`car_id`) report containing:
- **`findings[]`**: One record per detected damage with `damage_id`, `damage_type`, `damage_score`, `status` (`assigned` | `unassigned`), `assigned_parts[]` (`part_name`, `confidence`, `overlap_ratio`, `distance_px`, `assignment_method`), and `notes` (e.g., suppressed boundary bleed, semantic mismatch fallback). *Why:* Adjusters need traceable evidence linking each finding back to an exact detection and calibrated confidence, not an opaque summary string.
- **`part_summary`**: Map of `{part_name: [unique damage_types]}` (e.g., `front_bumper: ["crack", "dent"]`). *Why:* Repair estimators price labor and replacement parts per panel; grouping damages by part maps directly to body-shop line items.
- **`unassigned_damages[]` & `warnings[]`**: Detections too far from any valid part, dropped low-score noise, or repaired polygons. *Why:* Surfacing uncertainty prevents silent false negatives while keeping background false positives out of customer invoices.

---

## 2. Definition of Correct

Two reviewers must compute the **exact same score** for any predicted report against a ground-truth report:

1. **Canonical unit:** Reduce each report to a multiset of findings `(damage_type, part_set)` where `part_set` is the non-empty set of assigned `part_name`s (unassigned detections do not count as valid findings, and duplicate `(damage_type, part_set)` pairs are kept only if distinct damage instances exist in ground truth).
2. **Deterministic 1-to-1 matching:** Within each `damage_type`, find the maximum-weight 1-to-1 bipartite matching between predicted findings and ground-truth findings where edge weight is part-set Jaccard $J(P_{\text{pred}}, P_{\text{gt}}) = |P_{\text{pred}} \cap P_{\text{gt}}| / |P_{\text{pred}} \cup P_{\text{gt}}|$, requiring $J > 0$.
3. **Two deterministic metrics:**
   - **Strict Photo Pass (Binary):** A photo is **PASS** if and only if every ground-truth finding is matched with $J = 1.0$ and there are zero false-positive findings (Precision = Recall = 1.0).
   - **Finding F1 (Continuous):** Sum $J$ across matched pairs as weighted true positives ($\text{TP}_w$), then compute $\text{Precision} = \text{TP}_w / N_{\text{pred}}$, $\text{Recall} = \text{TP}_w / N_{\text{gt}}$, and $F_1 = 2PR / (P + R)$.

*Why this works:* Wrong damage classes score 0, missed panels or extra false-positive findings penalize Recall/Precision directly, and multi-part mistakes (e.g., predicting `{front_right_door}` instead of `{front_right_door, front_right_fender}`) receive exact 0.5 partial credit instead of arbitrary subjective judgment.

---

## 3. Ranked Failure Modes (Real-World Photos)

1. **Left/Right or Front/Rear Part Swaps on Tight Crops (Highest impact):** Close-up wheel or panel photos lack full-car context; swapping `front_left_tyre` and `rear_left_tyre` orders the wrong repair or disputes the wrong side of the vehicle, destroying user trust.
2. **Missed Thin/Low-Contrast Damage in Poor Lighting or Glare:** Reflections on glossy paint, shadows, and motion blur hide `scratch` and `crack` regions. False negatives on fleet returns mean unbilled repair losses.
3. **Background Cars, Reflections, and Dirt False Positives:** Parking-lot photos contain adjacent vehicles (as seen in `car01_front_bumper.jpg`) and pavement reflections that look like dents or cracks, flooding adjusters with noise.
4. **Missing/Under-Segmented Sub-Parts Causing Parent Misassignment:** If the part model misses `rear_left_light` or `front_right_mirror`, the assigner only sees `rear_bumper` or `front_right_door`, misrouting an electrical/glass replacement into bodywork.
5. **Multi-Angle Duplicate Counting (Car-level):** Counting the same bumper dent across 3 of 6 customer photos inflates repair payouts.

---

## 4. Data Strategy

**What data we need:** Real smartphone inspection photos captured from 1–4 metres across diverse angles, lighting (night, rain, harsh glare), vehicle colors (dark/metallic paint shows reflections), and backgrounds—not clean studio close-ups. Crucially, we need **car-level multi-view bundles** (`car_id` + 4–8 angles) paired with **body-shop repair invoices** (not just bounding-box annotator guesses) and balanced coverage of rare classes (`crack`, `flat_tyre`, `broken_lamp`).

**How to get it:**
1. **Bootstrap from historical claims/fleet archives:** Join existing inspection photos with settled repair estimates to create weak car-level labels and prioritize high-cost failure modes.
2. **Human-in-the-loop adjuster feedback:** Log every manual edit an adjuster makes to an auto-generated report (added missed scratches, corrected left/right parts, deleted reflections) as free, high-signal training corrections.
3. **Targeted hard-example collection & active learning:** Mine low-confidence predictions, unassigned detections, and wet/night/multi-car scenes for expert polygon annotation, using SAM-assisted pre-labeling with mandatory human seam verification.
