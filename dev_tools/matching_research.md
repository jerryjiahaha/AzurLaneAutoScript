# Template matching research — drift band & fallback plan

Status: research notes (2026-08-11). Live-recorded; commits: DAILY_SKIP 6114f0a, PQ shop 69d8076,
PQ page/MUNITIONS 1fba1b5.

## Problem

At 2560x1440, ALAS downscales to 720p (LANCZOS4). Check-type templates extracted from the
720p-era native render match the downscaled render at 0.72-0.81 (drift band), below the 0.85
appear threshold -> flows stuck. Affected so far: PRIVATE_QUARTERS_CHECK (0.784), MUNITIONS_CHECK
(0.728), PRIVATE_QUARTERS_SHOP_CHECK (0.745), DAILY_SKIP (0.754).

## Measured facts (DAILY_SKIP case, region 100x55)

- Old(720p-native) vs frame(1440p->720p): 0.393 direct / 0.813 with +-5px offset search.
- New (re-extracted from actual render) vs frame: 1.000.
- Old vs NEW (the "back to 720p with the new template" question): 0.813 — drift is BIDIRECTIONAL,
  a rendering-style difference (top rows: old light (114,156,218) vs current dark (56,69,88);
  uniform dark band = theme/border, not LANCZOS ringing).
- Downscale-method swap (AREA/LINEAR/NEAREST vs LANCZOS4): 0.813 -> 0.835 max. Not the lever.
- Both downscaled to 360p: 0.453. Worse. Multi-scale (0.85-1.0x): peak 0.481. Worse.
- Alternative metrics on old vs frame: SQDIFF_NORMED 0.089 (0=identical), CCORR_NORMED 0.956
  (brightness-biased, unreliable), HSV histogram CORREL 0.765, Canny edges 0.262.
- Discrimination is CLEAN: old template on unrelated screens (PQ shop, AWAKEN) = 0.187 / -0.069.
  Drift band 0.72-0.81 vs false band <=0.19 — gap >0.5.

## Decision points (user)

1. Per-asset refresh from actual render (current practice, 1.000 each) — zero risk, recurring.
2. Lower appear threshold to ~0.75 for check-class templates — fixes the class at once; risk:
   unseen false positives in 0.6-0.75 on other templates (the DORM 5-way weak-match case).
   Mitigation: drift-band flag + 2-frame confirmation, or HSV histogram gate.
3. **Fallback plan C (RECORDED, user approved as fallback)**: debug module auto-detects a check
   template repeatedly landing in the drift band (0.6-0.85) and FLAGS it for re-extraction
   (extract_template from the current render, mirror the same flow as the manual fixes).
   Not enabled — implement only if per-asset refresh keeps recurring.

## Open experiments

- Convolution / matrix-decomposition comparisons (both directions), with efficiency numbers.
  Outcome recorded in the session log (2026-08-11); not yet in this file.

## Experiment results (2026-08-11) — convolution & matrix decomposition

Case: DAILY_SKIP region 100x55, old template vs current frame. Threshold 0.85.

| method | hard case | PQ-shop (false) | AWAKEN (false) | cost |
|---|---|---|---|---|
| CCOEFF_NORMED +-5px (current) | 0.813 | 0.187 | -0.069 | 0.043 ms |
| **phaseCorrelate (Fourier, translation-robust)** | **0.933** | 0.024 | 0.095 | 0.054 ms |
| 2D-SVD row-space (k=10) | 0.766 | 0.506 | 0.610 | 3.4 ms (full SVD) |
| 2D-SVD col-space (k=10) | 0.856 | 0.411 | 0.534 | same |
| singular-spectrum cos | 1.0 (both) | ~1.0 | ~1.0 | 0 discrim |
| recon residual (k=10) | 0.201 | - | - | weak |

Findings:
- phaseCorrelate response 0.933 on the hard case, 0.024/0.095 on unrelated screens -
  better discrimination than the current metric AND above the 0.85 threshold without
  retuning. Same cost (0.054 ms). Symmetric in both directions (0.933 both ways).
- phaseCorrelate estimates the shift between the renders: (-0.3, -3.1) px — the button
  sits ~3px lower in the current render. Explains part of the CCOEFF drift (the +-5px
  search covers it, but phase-only correlation ignores amplitude differences).
- SVD approaches fail: singular spectrum has ZERO discrimination (energy content
  identical), row/col subspace gaps are weak (0.26-0.44), reconstruction residual
  (0.18-0.20) does not cleanly separate. 60x slower than matchTemplate.
- "both directions" adds nothing for equal-size regions (symmetric metrics).


## ADOPTED (2026-08-11, commit 18d0c36)

Phase fallback implemented in `Button.match` and `Button.match_luma`:
- `Button(..., phase_fallback=True)` opts in; CCOEFF matches in the drift band
  (floor 0.5 .. similarity) are re-verified with `cv2.phaseCorrelate` on the
  luma crop at the best-match point; accepted when response > 0.7.
- Opted in: PRIVATE_QUARTERS_CHECK, MUNITIONS_CHECK, PRIVATE_QUARTERS_SHOP_CHECK,
  DAILY_SKIP (the 4 known drifters). Future drifters: set the flag (or plan C).
- `appear(offset!=0)` routes to `Button.match` (COLOR) — both match and
  match_luma carry the fallback; the runtime RGB cc (0.754) -> luma phase 0.959
  verified through the real path.
- Harness: dev_tools/phase_fallback_test.py (true x {match, match_luma} accepted,
  current assets fast-path, 12 false cells rejected).
- The shift output (sub-pixel alignment) is NOT yet used for click coordinates;
  possible future improvement for the ENHANCE_CONFIRM click-landing class.
- Plan C (auto-detect drift band, flag re-extraction) remains the fallback if
  per-asset refresh keeps recurring.
