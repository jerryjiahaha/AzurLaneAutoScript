"""Offline higher-resolution support harness.

Run from the repo root with the ALAS python:

    ./toolkit/python.exe dev_tools/resolution_harness.py <file.png> [file2.png ...]
    ./toolkit/python.exe dev_tools/resolution_harness.py --folder <dir>
    ./toolkit/python.exe dev_tools/resolution_harness.py --folder <dir> --assets CAMPAIGN_CHECK,DORM_CHECK
    ./toolkit/python.exe dev_tools/resolution_harness.py --folder <dir> --twin <720p-dir>

Purpose: prove recognition at higher resolutions (1600x900 / 1920x1080 /
2560x1440) BEFORE touching any threshold. Every input PNG is normalized to the
1280x720 working space via module.device.screenshot.normalize_screen(), then a
fixed detection battery runs on the normalized image:

  * OCR probe: campaign oil counter (Digit on OCR_OIL).
  * Template battery: match_luma_result() similarity per manifest entry.
  * Pause-menu quit OCR (cnocr): run when the filename contains 'quit' or
    'pause', or when --quit-ocr is passed. Replicates the pipeline of
    Combat._ocr_detect_quit() (module/combat/combat.py) on a QUIT_OCR_AREA crop.
  * Twin diff: --twin <dir> holds native-720p PNGs with the SAME filename;
    OCR strings must be equal and per-template similarity deltas are reported.

Verdicts:
  FAIL if any template similarity is below the asset's call-site threshold
  (see MANIFEST), or if the OCR string mismatches the 720p twin.

The MANIFEST below is data-driven: extend it with (name, Button, threshold)
entries for the screens the user actually provides. The harness structure is
fixed; the manifest is the only part that grows.
"""

import argparse
import os
import sys

# Repo root on sys.path so `module.*` imports work regardless of how this is run
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cv2
import numpy as np

import module.config.server as server
from module.base.button import Button
from module.base.template import Template
from module.base.utils import crop, image_size
from module.campaign.assets import OCR_OIL
from module.combat_ui.assets import QUIT_OCR_AREA
from module.daily.assets import DAILY_PREV, DAILY_SKIP
from module.device.screenshot import normalize_screen
from module.handler.assets import GET_MISSION
from module.ocr.models import OCR_MODEL
from module.ocr.ocr import Digit
from module.ui.assets import CAMPAIGN_CHECK, DORM_CHECK, EXERCISE_CHECK, OS_CHECK

# ---------------------------------------------------------------------------
# Manifest: (name, Button, call-site similarity threshold)
# Thresholds are the values used at the asset's appear()/appear_then_click()
# call sites (default 0.85 unless the call site overrides it).
# ---------------------------------------------------------------------------
MANIFEST = [
    ('CAMPAIGN_CHECK', CAMPAIGN_CHECK, 0.85),  # Main lobby
    ('GET_MISSION', GET_MISSION, 0.85),        # Main lobby / mission popup
    ('DAILY_SKIP', DAILY_SKIP, 0.85),          # Daily
    ('DAILY_PREV', DAILY_PREV, 0.85),          # Daily
    ('EXERCISE_CHECK', EXERCISE_CHECK, 0.85),  # Exercise
    ('DORM_CHECK', DORM_CHECK, 0.85),          # Dorm
    ('OS_CHECK', OS_CHECK, 0.85),              # Opsi (Operation Siren)
]

# Pause-menu quit text per server, mirror of QUIT_TEXT_BY_SERVER in
# module/combat/combat.py
QUIT_TEXT_BY_SERVER = {
    'cn': ['退出战斗', '退出', '撤退'],
    'en': ['GIVEUP', 'GIVE UP', 'GIVE'],
    'jp': ['戦闘中止', '中止'],
    'tw': ['退出战斗', '退出', '撤退'],
}

QUIT_LANG_BY_SERVER = {'cn': 'cnocr', 'en': 'azur_lane', 'jp': 'cnocr', 'tw': 'cnocr'}


def _ocr_text_lines(mask):
    """Mirror of Combat._ocr_text_lines (module/combat/combat.py): group white
    text pixels into text line bounding boxes.

    Args:
        mask (np.ndarray): bool array, shape (height, width), True on text pixels.

    Returns:
        list[tuple]: [(x1, y1, x2, y2), ...], coordinates relative to the mask.
    """
    lines = []
    # Split rows into bands, 3 blank rows end a band
    row_hit = mask.any(axis=1)
    bands = []
    in_band = False
    gap = 0
    for y, hit in enumerate(row_hit):
        if hit:
            if not in_band:
                y1 = y
                in_band = True
            gap = 0
        elif in_band:
            gap += 1
            if gap > 2:
                bands.append((y1, y - 1))
                in_band = False
    if in_band:
        bands.append((y1, len(row_hit) - 1))

    for y1, y2 in bands:
        col_hit = mask[y1:y2 + 1].any(axis=0)
        gap_limit = max(3, (y2 - y1) // 6)
        in_col = False
        gap = 0
        for x, hit in enumerate(col_hit):
            if hit:
                if not in_col:
                    x1 = x
                    in_col = True
                gap = 0
            elif in_col:
                gap += 1
                if gap > gap_limit:
                    x2 = x - 1
                    if x2 - x1 >= 5 and y2 - y1 >= 8:
                        lines.append((x1, y1, x2, y2))
                    in_col = False
        if in_col:
            x2 = len(col_hit) - 1
            if x2 - x1 >= 5 and y2 - y1 >= 8:
                lines.append((x1, y1, x2, y2))
    return lines


def ocr_quit_text(image):
    """Replicate the quit-text OCR of Combat._ocr_detect_quit() on one image.

    Args:
        image (np.ndarray): 1280x720 normalized screenshot.

    Returns:
        (list[str], bool): (recognized text strings, whether any quit target matched)
    """
    area = QUIT_OCR_AREA.area
    image = crop(image, area)
    mask = image.min(axis=2) > 200
    lines = _ocr_text_lines(mask)
    if not lines:
        return [], False

    targets = QUIT_TEXT_BY_SERVER.get(server.server, QUIT_TEXT_BY_SERVER['cn'])
    ocr_model = OCR_MODEL.__getattribute__(QUIT_LANG_BY_SERVER.get(server.server, 'cnocr'))

    results = []
    matched = False
    for x1, y1, x2, y2 in lines:
        line_image = np.zeros((y2 - y1 + 1, x2 - x1 + 1), dtype=np.uint8)
        line_image[mask[y1:y2 + 1, x1:x2 + 1]] = 255
        if (x2 - x1 + 1) * 32 < 8 * (y2 - y1 + 1):
            continue
        text = ocr_model.ocr_for_single_line(line_image)
        if not text:
            continue
        text_str = ''.join(text).replace(' ', '').upper()
        results.append(text_str)
        if any(target in text_str for target in targets):
            matched = True
    return results, matched


def run_template_battery(image, names=None):
    """Run the template battery on a normalized image.

    Args:
        image (np.ndarray): 1280x720 normalized screenshot.
        names (set[str], None): Restrict to these manifest names, or None for all.

    Returns:
        list[(name, similarity, threshold, button)]
    """
    out = []
    for name, button, threshold in MANIFEST:
        if names is not None and name not in names:
            continue
        sim, _ = Template(button.file).match_luma_result(image)
        out.append((name, sim, threshold, button))
    return out


def run_ocr_battery(image):
    """OCR probe: campaign oil counter on the normalized image."""
    ocr = Digit(OCR_OIL, name='OCR_OIL', letter=(247, 247, 247), threshold=128)
    return ocr.ocr(image)


def run_quit_ocr(image):
    """Pause-menu quit OCR; returns (texts, matched)."""
    return ocr_quit_text(image)


def load_image(path):
    """Load a PNG as a BGR ndarray, matching screenshot-method output."""
    image = cv2.imread(path, cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f'Failed to load image: {path}')
    return image


def report_screenshot(path, image, twin_path=None, names=None, quit_ocr=False):
    """Run the battery on one screenshot and print the report.

    Returns:
        bool: PASS / FAIL
    """
    normalized, _area, native = normalize_screen(image)
    w, h = image_size(normalized)
    assert (w, h) == (1280, 720), f'{path}: normalized size is {w}x{h}, expected 1280x720'

    print(f'\n=== Screenshot: {path}')
    print(f'    Native {native[0]}x{native[1]} -> normalized {w}x{h}')

    fails = []

    # OCR probe
    oil = run_ocr_battery(normalized)
    print(f'[OCR] oil counter: {oil}')

    # Template battery
    sims = {}
    for name, sim, threshold, _ in run_template_battery(normalized, names=names):
        sims[name] = sim
        status = 'PASS' if sim >= threshold else 'FAIL'
        if status == 'FAIL':
            fails.append(f'{name} sim {sim:.3f} < threshold {threshold}')
        print(f'[TEMPLATE] {name}: sim={sim:.3f} (threshold {threshold}) {status}')

    # Pause-menu quit OCR
    if quit_ocr or 'quit' in os.path.basename(path).lower() or 'pause' in os.path.basename(path).lower():
        texts, matched = run_quit_ocr(normalized)
        print(f'[QUIT_OCR] texts={texts} quit_target_matched={matched}')

    # Twin diff
    if twin_path:
        twin = load_image(twin_path)
        twin_w, twin_h = image_size(twin)
        if (twin_w, twin_h) != (1280, 720):
            print(f'[TWIN] WARNING: twin {twin_path} is {twin_w}x{twin_h}, not 1280x720; skipping twin diff')
        else:
            twin_oil = run_ocr_battery(twin)
            oil_equal = str(twin_oil) == str(oil)
            if not oil_equal:
                fails.append(f'OCR mismatch vs twin: {oil} != {twin_oil}')
            print(f'[TWIN] {twin_path}: OCR {oil} vs twin {twin_oil} '
                  f'({"equal" if oil_equal else "MISMATCH"})')
            for name, sim, _, _ in run_template_battery(twin, names=names):
                if name in sims:
                    delta = sims[name] - sim
                    print(f'[TWIN] {name}: sim delta {delta:+.3f} (hi-res {sims[name]:.3f} vs 720p {sim:.3f})')

    verdict = 'PASS' if not fails else 'FAIL'
    for fail in fails:
        print(f'[FAIL] {fail}')
    print(f'[VERDICT] {verdict}')
    return verdict == 'PASS'


def main():
    ap = argparse.ArgumentParser(description='Offline higher-resolution recognition harness')
    ap.add_argument('files', nargs='*', help='PNG screenshots to test')
    ap.add_argument('--folder', help='Directory to scan for PNGs (recursive)')
    ap.add_argument('--twin', help='Directory of native-720p twins, matched by filename')
    ap.add_argument('--assets', help='Comma-separated manifest subset, e.g. CAMPAIGN_CHECK,DORM_CHECK')
    ap.add_argument('--quit-ocr', action='store_true', help='Always run the pause-menu quit OCR')
    args = ap.parse_args()

    files = list(args.files)
    if args.folder:
        if not os.path.isdir(args.folder):
            print(f'ERROR: folder not found: {args.folder}')
            sys.exit(2)
        for root, _, names in os.walk(args.folder):
            for name in sorted(names):
                if name.lower().endswith('.png'):
                    files.append(os.path.join(root, name))

    if not files:
        ap.print_help()
        sys.exit(2)

    names = set(args.assets.split(',')) if args.assets else None

    all_pass = True
    for file in files:
        try:
            image = load_image(file)
        except ValueError as e:
            print(f'[SKIP] {file}: {e}')
            all_pass = False
            continue
        twin_path = None
        if args.twin:
            candidate = os.path.join(args.twin, os.path.basename(file))
            if os.path.isfile(candidate):
                twin_path = candidate
            else:
                print(f'[TWIN] no twin found for {file} in {args.twin}')
        all_pass &= report_screenshot(file, image, twin_path=twin_path, names=names, quit_ocr=args.quit_ocr)

    print(f'\n{"ALL PASS" if all_pass else "FAILURES PRESENT"}')
    sys.exit(0 if all_pass else 1)


if __name__ == '__main__':
    main()
