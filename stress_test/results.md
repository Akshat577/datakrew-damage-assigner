# Part 2c Stress-Test Results

Each corruption was evaluated across **20 seeded trials per photo** (100 photo runs per scenario) against the 5-photo ground-truth reports using the Part 1 scoring rubric.

| Scenario | Photo Pass Rate | Precision | Recall | Finding F1 | Exact Finding Rate | Unassigned Rate |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Baseline (Clean GT) | 100.0% | 1.000 | 1.000 | 1.000 | 100.0% | 0.0% |
| 1. Mask 160x160 + Shift | 84.0% | 0.977 | 0.977 | 0.977 | 96.4% | 0.0% |
| 2. Part Erosion + Dropout | 54.0% | 0.864 | 0.784 | 0.809 | 76.2% | 10.6% |
| 3. Class/LR Noise + FP | 16.0% | 0.565 | 0.676 | 0.608 | 67.0% | 11.0% |
| 4. Combined (All 3) | 9.0% | 0.492 | 0.545 | 0.503 | 53.3% | 17.9% |

![Stress test comparison](stress_test_chart.png)

## Conclusions

Upstream class confusion, left/right part swaps, and false positives hurt the report most because geometric assignment cannot correct mislabeled damage classes or swapped left/right panel names, causing both precision and recall to drop sharply. Part erosion and missing-part dropouts are the second largest driver of failure: while proximity snapping rescues small boundary gaps, a dropped part forces damages either to go unassigned or to fall back onto an adjacent panel. By contrast, `160x160` RLE mask quantization and ±14 px spatial jitter barely hurt Finding F1 thanks to sliver filtering, marginal-coverage bleed suppression, and semantic compatibility tie-breaking. Therefore, we should fix upstream part recall (especially small/nested parts and left/right orientation) and damage classification calibration before investing in higher-resolution segmentation masks.
