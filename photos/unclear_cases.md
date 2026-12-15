# Part 2b Dataset & Unclear Annotation Cases

All five photos are real-world Creative Commons / public domain images sourced from Wikimedia Commons (stored locally under `photos/images/`). Annotations were drawn manually by inspecting pixel-grid overlays (no external auto-segmentation model was used).

## Photo Sources

1. `car01_front_bumper.jpg` (`1280x960`) — Wikimedia Commons: `File:Broken_car_front_bumper.jpg`
2. `car02_side_door.jpg` (`1280x960`) — Wikimedia Commons: `File:Damaged_car_door.jpg`
3. `car03_rear_taillight.jpg` (`1280x853`) — Wikimedia Commons: `File:Damaged_red_car_with_broken_taillight_on_a_gravel_surface_near_other_vehicles_in_a_repair_area.jpg`
4. `car04_flat_tyre.jpg` (`1280x720`) — Wikimedia Commons: `File:Flat_tire_2.jpg`
5. `car05_windshield_crack.jpg` (`1280x960`) — Wikimedia Commons: `File:A_cracked_windshield.jpg`

---

## Unclear Cases & Annotation Decisions

1. **Multi-vehicle background distraction (`car01_front_bumper.jpg`)**
   - *Ambiguity*: Two other damaged cars are visible behind the blue BMW (a black Skoda Yeti with a taped windshield and a grey hatchback).
   - *Decision*: Annotated only the primary foreground vehicle (`car01`). In production, upstream object/vehicle instance grouping is required so damages on background cars are not merged into the claimant's report.

2. **Torn/missing grille and bumper trim (`car01_front_bumper.jpg`)**
   - *Ambiguity*: The left kidney grille insert is missing/broken and the lower bumper valence is torn loose. The canonical label set (`broken_glass`, `flat_tyre`, `broken_lamp`, `dent`, `scratch`, `crack`) has no `missing_part` or `torn_trim` class.
   - *Decision*: Labeled the crushed bumper shell/crash-bar deformation as `dent`, the split lower valence/mesh as `crack` on `front_bumper`, and the broken grille housing as `crack` on `front_grille`. Also verified `front_left_light` is intact (no `broken_lamp` annotated).

3. **Plastic-taped missing window (`car02_side_door.jpg`)**
   - *Ambiguity*: The `front_right_window` glass is completely gone and covered with clear plastic sheeting and black duct tape, so no glass shards are visible.
   - *Decision*: Annotated as `broken_glass` on `front_right_window` because a taped-over window opening is functionally an unglazed/shattered window requiring glass replacement.

4. **Shattered wing mirror (`car02_side_door.jpg`)**
   - *Ambiguity*: The `front_right_mirror` is smashed; mirror glass vs. plastic housing damage could be labeled `broken_glass` or `crack`.
   - *Decision*: Labeled `broken_glass` on `front_right_mirror` because the reflective mirror surface is missing/shattered.

5. **Door-to-fender boundary dent vs. scratch (`car02_side_door.jpg`)**
   - *Ambiguity*: The deep door crease (`d2`) stops right at the vertical door-fender seam, while a separate fender crease (`d4`) sits above the wheel arch and a scrape (`d3`) crosses the seam.
   - *Decision*: Kept `d2` (`front_right_door`) and `d4` (`front_right_fender`) as separate `dent` instances separated by the panel gap, and annotated `d3` (`scratch`) as a single cross-panel region spanning both `front_right_door` and `front_right_fender`.

6. **Hanging taillight bulb tray overlapping bumper gap (`car03_rear_taillight.jpg`)**
   - *Ambiguity*: The exposed bulb carrier hangs down to the lower edge of the `rear_left_light` cutout, sitting millimeters above `rear_bumper`.
   - *Decision*: Assigned `broken_lamp` exclusively to `rear_left_light`, not `rear_bumper`, since the bumper itself is structurally intact.

7. **Co-located dent and paint chip on trunk (`car03_rear_taillight.jpg`)**
   - *Ambiguity*: The upper `trunk_lid` has a soft impact indentation with a sharp vertical paint gouge inside it—could be one `dent` or `dent` + `scratch`.
   - *Decision*: Annotated both (`d2: dent` for the broader depression, `d3: scratch` for the bare-metal paint gouge) because dent-pulling (PDR) vs. repainting are distinct repair operations.

8. **Left/right wheel ambiguity on tight crop (`car04_flat_tyre.jpg`)**
   - *Ambiguity*: From a tight wheel-well crop alone, `front_left_tyre` vs. `rear_left_tyre` is easy to confuse.
   - *Decision*: Identified as `rear_left_tyre` using the door-sill corner on the left and the wrap-around `rear_bumper` seam on the right.

9. **Flat tyre outline extent (`car04_flat_tyre.jpg`)**
   - *Ambiguity*: Whether `flat_tyre` should outline the entire tyre or only the visibly buckled lower sidewall touching the asphalt.
   - *Decision*: Outlined the flattened lower sidewall bulge (`d1`) so it tests partial-overlap assignment against the full `rear_left_tyre` polygon (`p1`).

10. **Spiderweb windshield fracture: `crack` vs. `broken_glass` (`car05_windshield_crack.jpg`)**
    - *Ambiguity*: Long radial fractures radiate across a wet `windshield`, without glass falling out.
    - *Decision*: Labeled `crack` (radiating fracture lines still held by the laminated PVB layer) rather than `broken_glass` (shattered/missing pane), though in insurance workflows both often trigger windshield replacement.
