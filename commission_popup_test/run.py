import time
import os
import cv2
import numpy as np
import sys
import argparse
from pathlib import Path

# Ensure project root is on sys.path for module imports
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)
from datetime import datetime

from module.config.config import AzurLaneConfig
from module.config.server import set_server
from module.device.device import Device
from module.logger import logger

from module.base.button import Button
from module.ui.assets import COMMISSION_CHECK, REWARD_CHECK, REWARD_GOTO_COMMISSION
from module.commission.assets import REWARD_1, EXP_INFO_S_REWARD, REWARD_SAVE_CLICK
from module.combat.assets import GET_ITEMS_1, GET_ITEMS_2, GET_ITEMS_3, GET_SHIP
from module.ui_white.assets import REWARD_1_WHITE, REWARD_GOTO_COMMISSION_WHITE

from module.ocr.ocr import Ocr
from module.base.utils import save_image as _save_image

# ---------------------------------------------------------------------------
# Screenshot helper
# ---------------------------------------------------------------------------
SCREENSHOT_DIR = "./screenshots/commission_popup_test"


def save_screenshot(device, label):
    os.makedirs(SCREENSHOT_DIR, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:20]
    path = os.path.join(SCREENSHOT_DIR, f"{ts}_{label}.png")
    _save_image(device.image, path)
    logger.info(f"Screenshot saved: {path}")
    return path


# ---------------------------------------------------------------------------
# OCR popup region definitions  (JP 1280x720)
# ---------------------------------------------------------------------------
POPUP_ITEM_NAME = Ocr(
    buttons=(538, 120, 742, 160),
    lang='jp',
    letter=(255, 255, 255),
    threshold=128,
    name='POPUP_ITEM_NAME'
)
POPUP_SHIP_NAME = Ocr(
    buttons=(300, 80, 700, 180),
    lang='jp',
    letter=(255, 255, 255),
    threshold=128,
    name='POPUP_SHIP_NAME'
)
POPUP_COMMISSION_TITLE = Ocr(
    buttons=(300, 80, 700, 200),
    lang='jp',
    letter=(255, 240, 200),
    threshold=128,
    name='POPUP_COMMISSION_TITLE'
)
POPUP_EXP_INFO = Ocr(
    buttons=(498, 140, 557, 154),
    lang='jp',
    letter=(233, 241, 127),
    threshold=128,
    name='POPUP_EXP_INFO'
)

# Toast text region (dark horizontal panel, y=310-340)
TOAST_TEXT = Ocr(
    buttons=(120, 310, 1149, 340),
    lang='jp',
    letter=(255, 255, 255),
    threshold=128,
    name='TOAST_TEXT'
)

# Oil-cap keyword detection
OIL_CAP_KEYWORDS = ['燃料', '上限', '受取']


def detect_oil_cap(text):
    """Check if OCR text contains oil-cap keywords. Returns True if any keyword found."""
    for kw in OIL_CAP_KEYWORDS:
        if kw in text:
            return True
    return False


# ---------------------------------------------------------------------------
# Page detection helpers
# ---------------------------------------------------------------------------
def is_on_reward(image):
    return REWARD_CHECK.appear_on(image)


def is_on_commission(image):
    return COMMISSION_CHECK.appear_on(image)


# ---------------------------------------------------------------------------
# Template matching helpers  (Steps 4 & 5)
# ---------------------------------------------------------------------------
def template_match(image, ref_button, threshold=0.75):
    """Template-match a Button's crop against the image. Returns (score, (x, y)) or (0, None)."""
    ref_img = cv2.imread(ref_button.file)
    if ref_img is None:
        return 0, None
    area = ref_button.area
    template = ref_img[area[1]:area[3], area[0]:area[2]]
    if template.size == 0:
        return 0, None
    gray_img = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    gray_tpl = cv2.cvtColor(template, cv2.COLOR_BGR2GRAY)
    result = cv2.matchTemplate(gray_img, gray_tpl, cv2.TM_CCOEFF_NORMED)
    min_val, max_val, min_loc, max_loc = cv2.minMaxLoc(result)
    if max_val >= threshold:
        return max_val, max_loc
    return 0, None


def detect_and_click_wancheng(device):
    """Detect the 完成 button via template matching and click it.
    Returns True if button was found and clicked."""
    score, pos = template_match(device.image, REWARD_1, threshold=0.75)
    if score == 0:
        logger.info("完成 button NOT detected via template matching.")
        return False
    logger.info(f"完成 button detected: score={score:.4f} at {pos}")
    save_screenshot(device, "before_click")
    before = device.image.copy()
    device.click(REWARD_1)
    time.sleep(0.5)
    device.screenshot()
    save_screenshot(device, "after_click")
    after = device.image
    diff = cv2.absdiff(before, after)
    diff_gray = cv2.cvtColor(diff, cv2.COLOR_BGR2GRAY)
    changed_pixels = int((diff_gray > 30).sum())
    total_pixels = diff_gray.size
    logger.info(f"Pixel diff: {changed_pixels}/{total_pixels} ({100*changed_pixels/total_pixels:.1f}%)")
    diff_path = os.path.join(SCREENSHOT_DIR, "diff_after_click.png")
    _save_image(diff, diff_path)
    logger.info(f"Diff image saved: {diff_path}")

    # OCR the toast text from the after-click screenshot
    toast_text = TOAST_TEXT.ocr(after)
    logger.info(f"Toast OCR: [{toast_text}]")
    oil_cap = detect_oil_cap(toast_text)
    logger.info(f"Oil cap detected: {oil_cap}")
    # Save toast crop for visual inspection
    toast_crop = after[310:340, 120:1149]
    toast_crop_path = os.path.join(SCREENSHOT_DIR, "toast_crop.png")
    _save_image(toast_crop, toast_crop_path)
    logger.info(f"Toast crop saved: {toast_crop_path}")

    return True


def rapid_click_wancheng(device, n=3, interval=0.3):
    """Click the 完成 button n times rapidly, then capture toast state.
    The toast auto-disappears; rapid clicks within 1s may stack multiple toasts."""
    score, pos = template_match(device.image, REWARD_1, threshold=0.75)
    if score == 0:
        logger.info("完成 button NOT detected for rapid-click test.")
        return
    logger.info(f"Rapid-click test: {n} clicks at {interval}s intervals")
    for i in range(n):
        device.click(REWARD_1)
        if i < n - 1:
            time.sleep(interval)
    # Screenshot immediately after last click, before toasts fade
    time.sleep(0.15)
    device.screenshot()
    save_screenshot(device, f"rapid_{n}clicks")
    toast_text = TOAST_TEXT.ocr(device.image)
    logger.info(f"Rapid-click toast OCR: [{toast_text}]")
    logger.info(f"Oil cap detected: {detect_oil_cap(toast_text)}")


# ---------------------------------------------------------------------------
# Main rewards loop  (Step 2)
# ---------------------------------------------------------------------------
def run_reward_loop(device):
    save_screenshot(device, "initial_reward")
    max_loops = 30
    loop_count = 0

    while loop_count < max_loops:
        loop_count += 1
        device.screenshot()
        image = device.image

        if is_on_commission(image):
            logger.info("Back on commission page -- rewards done.")
            break

        handled = False

        # 1) Item reward popups (GET_ITEMS_1, GET_ITEMS_2, GET_ITEMS_3)
        for btn in [GET_ITEMS_1, GET_ITEMS_2, GET_ITEMS_3]:
            if btn.appear_on(image):
                logger.info(f"Detected: {btn.name}")
                item_text = POPUP_ITEM_NAME.ocr(image)
                logger.info(f"  OCR item text: {item_text}")
                save_screenshot(device, f"item_popup_{btn.name}")
                device.click(btn)
                time.sleep(0.5)
                handled = True
                break
        if handled:
            continue

        # 2) EXP info bar
        if EXP_INFO_S_REWARD.appear_on(image):
            logger.info("Detected: EXP_INFO_S_REWARD")
            exp_text = POPUP_EXP_INFO.ocr(image)
            logger.info(f"  OCR exp text: {exp_text}")
            save_screenshot(device, "exp_info")
            device.click(EXP_INFO_S_REWARD)
            time.sleep(0.5)
            continue

        # 3) Commission complete button (REWARD_1 or REWARD_1_WHITE)
        for btn in [REWARD_1, REWARD_1_WHITE]:
            if btn.appear_on(image):
                logger.info(f"Detected: {btn.name}")
                title_text = POPUP_COMMISSION_TITLE.ocr(image)
                logger.info(f"  OCR commission title: {title_text}")
                save_screenshot(device, f"commission_reward_{btn.name}")
                device.click(btn)
                time.sleep(0.5)
                handled = True
                break
        if handled:
            continue

        # 4) Ship acquisition popup
        if GET_SHIP.appear_on(image):
            logger.info("Detected: GET_SHIP")
            ship_text = POPUP_SHIP_NAME.ocr(image)
            logger.info(f"  OCR ship text: {ship_text}")
            save_screenshot(device, "ship_popup")
            device.click(GET_SHIP)
            time.sleep(0.5)
            continue

        # 5) GOTO_COMMISSION -- exit rewards, back to commission
        for btn in [REWARD_GOTO_COMMISSION, REWARD_GOTO_COMMISSION_WHITE]:
            if btn.appear_on(image):
                logger.info(f"Detected: {btn.name} -- navigating to commission")
                save_screenshot(device, "goto_commission")
                device.click(btn)
                time.sleep(1.0)
                handled = True
                break
        if handled:
            continue

        # Fallback: nothing detected
        logger.warning(f"Loop {loop_count}: nothing detected, saving debug shot")
        save_screenshot(device, f"unknown_state_{loop_count}")
        time.sleep(1.0)

    logger.info("Done.")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(description='Commission popup test & oil-cap judgment')
    parser.add_argument('--simulate', nargs='*', metavar='PATH',
                        help='Run in simulation mode using saved screenshots instead of ADB.')
    parser.add_argument('--simulate-dir', metavar='DIR',
                        help='Simulate all before/after pairs in a directory.')
    parser.add_argument('--wancheng-template', metavar='PATH',
                        help='Path to REWARD_1.png template for headless simulation.')
    args = parser.parse_args()

    # --- Simulation mode ---
    if args.simulate is not None or args.simulate_dir is not None:
        from commission_popup_test.judge import (
            judge_completion, init_wancheng_template,
            template_match as tm, pixel_diff_pct, _load_wancheng_template
        )

        # Load template
        if args.wancheng_template:
            init_wancheng_template(args.wancheng_template)
        else:
            # Use project infrastructure
            set_server('jp')
            _load_wancheng_template()

        def judge_pair(before_path, after_path, label=''):
            before = cv2.imread(before_path)
            after = cv2.imread(after_path)
            if before is None:
                print(f'MISSING before: {before_path}')
                return
            if after is None:
                print(f'MISSING after: {after_path}')
                return
            result = judge_completion(before, after)
            print(f"\n{'='*60}")
            print(f"Judgment: {label} {before_path} -> {after_path}")
            print(f"  State:         {result.state}")
            print(f"  Before score:  {result.wancheng_score:.4f} at {result.wancheng_position}")
            print(f"  After score:   {result.after_wancheng_score:.4f}")
            print(f"  Pixel diff:    {result.pixel_diff_pct:.1f}%")
            print(f"  Diagnosis:     {result.diagnosis}")
            return result

        if args.simulate_dir:
            d = Path(args.simulate_dir)
            # Find matching before/after pairs by timestamp prefix
            files = sorted(d.glob('*.png'))
            before_files = [f for f in files if 'before_click' in f.name]
            after_files = [f for f in files if 'after_click' in f.name]
            # Pair by timestamp prefix (first 15 chars = YYYYMMDD_HHMMSS)
            pairs = []
            for bf in before_files:
                prefix = bf.name[:20]
                matching = [af for af in after_files if af.name[:20] == prefix]
                if matching:
                    pairs.append((str(bf), str(matching[0])))
            if not pairs:
                print('No before/after pairs found.')
            for bpath, apath in pairs:
                judge_pair(bpath, apath)
            # Also judge any single unknown_page screenshots
            unknown = [f for f in files if 'unknown_page' in f.name]
            for uf in unknown:
                img = cv2.imread(str(uf))
                if img is not None:
                    from commission_popup_test.judge import _WANCHENG_BUTTON_CROP
                    score, pos = tm(img, _WANCHENG_BUTTON_CROP, threshold=0.75)
                    status = 'FOUND' if pos else 'NOT FOUND'
                    print(f'Unknown page {uf.name}: 完成 {status} (score={score:.4f})')
            return

        if args.simulate is not None:
            if len(args.simulate) >= 2:
                judge_pair(args.simulate[0], args.simulate[1])
            elif len(args.simulate) == 1:
                # Single image: just detect 完成 button
                img = cv2.imread(args.simulate[0])
                if img is not None:
                    from commission_popup_test.judge import _WANCHENG_BUTTON_CROP
                    score, pos = tm(img, _WANCHENG_BUTTON_CROP, threshold=0.75)
                    status = 'FOUND' if pos else 'NOT FOUND'
                    print(f'{args.simulate[0]}: 完成 {status} (score={score:.4f} at {pos})')
            else:
                # No paths given: run on known pairs in default screenshot dir
                parser.print_help()
            return

    # --- Live mode (unchanged) ---
    set_server('jp')

    logger.info("Connecting to device (NO initialization clicks)...")
    config = AzurLaneConfig(config_name='commission_popup_test', task=None)
    device = Device(config=config)
    device.screenshot()
    logger.info(f"Connected. Image shape: {device.image.shape}")

    device.screenshot()
    on_reward = is_on_reward(device.image)
    on_commission = is_on_commission(device.image)
    logger.info(f"Page state: reward={on_reward}, commission={on_commission}")

    # Fallback: try template matching for the 完成 button
    if not on_reward and not on_commission:
        found = detect_and_click_wancheng(device)
        if found:
            # Also run rapid-click test to observe stacking behavior
            rapid_click_wancheng(device)
            return

    if on_commission:
        logger.info("On commission page -- nothing to receive.")
        save_screenshot(device, "commission_page")
        return

    if not on_reward:
        logger.warning("Not on reward or commission page. Aborting (no navigation).")
        save_screenshot(device, "unknown_page")
        return

    run_reward_loop(device)


if __name__ == '__main__':
    main()
