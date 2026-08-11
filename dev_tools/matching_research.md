# Template matching — rendering drift and the phase-correlation fallback

Research notes on check-type template drift and the adopted fix.

## Problem

On high-resolution devices (2560x1440), ALAS downscales every frame to the
720p working space (LANCZOS4). Check-type templates extracted from an older
native-720p render match the downscaled render at 0.72-0.81 (drift band),
below the 0.85 appear threshold, so flows wait forever. Affected checks:
PRIVATE_QUARTERS_CHECK (0.784), MUNITIONS_CHECK (0.728),
PRIVATE_QUARTERS_SHOP_CHECK (0.745), DAILY_SKIP (0.754).

## Measured facts (DAILY_SKIP case, region 100x55)

- Old (720p-native) vs current frame: 0.393 direct / 0.813 with +-5px offset
  search; the drift is BIDIRECTIONAL (the current-render asset would also
  drift on a native-720p client).
- The difference is a rendering-style change (background/border/strokes), not
  a scale or downscale artifact: downscale-method swaps (AREA/LINEAR/NEAREST
  vs LANCZOS4) move the score at most +0.02; downscaling BOTH sides to 360p
  is worse (0.453); multi-scale matching peaks at 0.481.
- Alternative metrics on old vs frame: TM_SQDIFF_NORMED 0.089 (0=identical),
  TM_CCORR_NORMED 0.956 (brightness-biased, unreliable), HSV histogram 0.765,
  Canny edges 0.262. SVD-based comparisons fail: the singular spectrum has no
  discrimination (identical energy), row/column subspaces leave weak gaps and
  cost ~60x more.
- Fourier phase correlation (cv2.phaseCorrelate) is the robust metric: it is
  amplitude-insensitive and translation-robust, and it estimates the actual
  sub-pixel offset between renders.

## Calibration matrix

| method | hard case (drifted true) | unrelated screens |
|---|---|---|
| CCOEFF_NORMED +-5px | 0.71-0.81 | <= 0.19 |
| phaseCorrelate | 0.82-0.97 | <= 0.28 |

The drift band and the false-positive band are separated by > 0.5, so a phase
threshold of 0.7 is safe with a large margin.

## Adopted fix

`Button.match` / `Button.match_luma` accept an optional `phase_fallback=True`.
When CCOEFF lands in the drift band (floor 0.5 .. similarity), the template-
sized crop at the best-match point is verified with phase correlation and the
match is accepted when the response exceeds 0.7. Opted in: the four drifted
checks above plus DOCK_EMPTY (which matched the empty-dock indicator at
0.849, a hair below threshold, and silently broke the empty-dock exit path
of awaken/retire flows).

Harness: dev_tools/phase_fallback_test.py (repo-asset based; synthetic
Gaussian-blur drift pushes CCOEFF into the band, phase accepts true frames
and rejects unrelated screens).

## Fallback plan (not enabled)

If per-asset refresh keeps recurring after new theme/rendering changes: have
the debug module auto-detect a check template repeatedly landing in the drift
band and flag it for re-extraction from the current render (mirroring the
manual refresh flow). This is intentionally not implemented yet; the phase
fallback already absorbs the current drift class.
