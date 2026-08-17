# Resolution + themed-OCR remediation plan

## Objective
Make the equal-ratio high-resolution path (1600x900 / 1920x1080 / 2560x1440)
and arbitrary-resolution letterbox path work for themed UI text recognition.

## TODO

- [~] T1 Branch `fix/resolution-themed-ocr` created in the current checkout;
      separate `git worktree add` is pending shell availability
- [x] T2 Verify raw screencap channel contract and add regression (no production
      conversion change needed)
- [x] T3 Make themed popup-confirm OCR robust to RGB/BGR input
- [x] T4 Extract shared themed-OCR helper; reuse it in popup-confirm and pause-quit
- [x] T5 Harden `normalize_screen()` ultrawide letterbox fallback with centered
      16:9 crop
- [x] T6 Fix HierarchyButton coordinate mapping for minitouch / MaaTouch
- [x] T7 Add offline regression harness covering multiple resolutions and both
      channel orders
- [ ] T8 Run verification and update TODO / logs
- [ ] T9 Extend native-crop OCR to non-zero device orientations

## Regression criteria
- 1280x720 native fixture stays unchanged.
- 1600x900, 1920x1080, 2560x1440 direct 16:9 inputs normalize to 1280x720.
- Letterboxed 16:10 black bars are detected and cropped; 21:9 gray bars use the
  centered 16:9 fallback.
- Raw screencap channel conversion stays compatible with existing consumers.
- Themed confirm OCR returns the same result for RGB and BGR inputs.
- Pause-menu quit OCR returns the same result after 720p normalization.
- Orientation-0 native crops map back to 720p click coordinates.
