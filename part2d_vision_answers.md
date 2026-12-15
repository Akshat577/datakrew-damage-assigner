# Part 2d — Vision Questions

## 1. Domain Shift: Close-Up Public Data to 3m Poor-Light Customer Photos

At 3 metres in low light, vehicle damages occupy far fewer pixels (thin scratches and hairline cracks drop below 2–4 px width), while ISO noise, compression artifacts, motion blur, and underexposure erase the high-frequency edge cues the model learned on crisp close-ups. Confidence scores also become overconfident or collapse unpredictably, driving high false-negative rates on `scratch`, `crack`, and `dent`.

**Cheap checks before labeling new data:**
1. **Synthetic degradation stress test:** Downscale, darken, add sensor noise, and apply motion blur to the existing clean validation set to measure mAP@50 and recall drop by damage class.
2. **Unlabeled production telemetry (~100 customer photos):** Run the model and compare confidence score distributions, predicted mask area histograms, and unassigned-damage rates against the close-up validation baseline, then visually audit the lowest-confidence and zero-detection images.

---

## 2. Deduplicating Damages Across 6 Multi-Angle Photos of One Car

Group all photo findings by `car_id` and bucket by `(canonical_part_name, damage_type)`. When two photos report the same `(front_left_door, dent)`, normalize each damage geometry into **part-local coordinates** `(u, v)` using the enclosing `front_left_door` bounding box or homography/keypoint alignment (e.g., door handle, wheel arch, pillar corners). Merge detections whose part-local boxes overlap (`IoU > 0.3` or normalized center distance `< 0.15`) and whose cropped visual embeddings (e.g., DINOv2/CLIP cosine similarity) match, retaining the highest-confidence crop as the canonical finding and linking all supporting photos as evidence.

**Where it breaks:**
- Two distinct dents close together on the same door merge into one if perspective foreshortening shifts `(u, v)`.
- Extreme grazing angles or partial door occlusion distort part-local bounding boxes.
- Upstream part mislabeling (one angle says `front_left_door`, another says `rear_left_door`) prevents bucket matching altogether.

---

## 3. Is Mask IoU Good for Long, Thin Scratches?

**No.** Mask IoU severely penalizes tiny boundary offsets on thin structures. A 2 px wide, 300 px long scratch (`600 px²`) shifted laterally by just 2 px has **zero pixel overlap (`IoU = 0.0`)**, even though the prediction is visually accurate for reporting. Conversely, coarse RLE masks (`160x160`) thicken thin scratches by 3–4×, artificially collapsing IoU below 0.25 even when centered perfectly on the scratch.

**Better alternatives:**
1. **Tolerance-dilated Boundary F-score / Dilated Dice:** Dilate both predicted and ground-truth masks by a small tolerance radius (e.g., $r = 4\text{ px}$ scaled by image size) before computing Precision, Recall, and F1.
2. **clDice (centerline Dice):** Skeletonize both masks to 1-px centerlines and measure topology-preserving centerline recall and precision—invariant to slight thickness errors.

---

## 4. Interpreting the Segmentation Results & Next Steps

```
scratch: train 0.85 -> test 0.47 (small: 0.09, n=820)
crack:   train 0.80 -> test 0.29 (small: 0.05, n=120)
```

**Diagnosis:** Two compounding issues: (1) **Scale collapse** on thin/small targets (`0.05–0.09` small-object mAP vs. `0.62–0.70` for glass/tyres), and (2) **Severe overfitting** (`0.85 → 0.47`, `0.80 → 0.29`), worsened for `crack` by **class scarcity** (`n=120`).

**Ordered next steps:**
1. **Increase input resolution / tiled cropping:** At low resolutions, 2-px cracks vanish in early strides; tiling preserves thin features immediately.
2. **Class & loss rebalancing:** Oversample `crack` and small scratches; train with Focal + Tversky/clDice loss so tiny masks drive gradients.
3. **Photometric/scale augmentations:** Add scale-down crops, blur, glare, and color jitter to close the train–test gap.
4. **Label error audit:** Check test failures for `crack` vs. `scratch` annotation noise before further tuning.
