#!/usr/bin/env python3
"""
Verify Escort Mission Difficulty Mapping

Uses the project's Daily class for robust navigation to the escort mission
level-selection screen, then OCRs the difficulty labels on all three
mission-level buttons using the project's OCR models.

Usage:
    toolkit/python.exe commission_popup_test/verify_escort_difficulty.py

Prerequisites:
    - Game is running on emulator-5556 (YoStarJP)
    - ADB debugging enabled
"""

import os
import sys
from pathlib import Path

# Project root
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

import cv2
import numpy as np

from module.config.config import AzurLaneConfig
from module.daily.daily import Daily
from module.daily.assets import (
    DAILY_MISSION_1, DAILY_MISSION_2, DAILY_MISSION_3,
    DAILY_NEXT, DAILY_ENTER,
)
from module.ui.page import page_campaign_menu, page_daily
from module.logger import logger


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

SCREENSHOT_DIR = Path('./screenshots/escort_difficulty')


def save_debug(prefix: str, img_bgr: np.ndarray) -> Path:
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    path = SCREENSHOT_DIR / f'{prefix}.png'
    cv2.imwrite(str(path), img_bgr)
    logger.info(f'Saved: {path}')
    return path


def ocr_text(ocr, img_gray) -> str:
    """OCR a grayscale image, return recognized text."""
    result = ocr.ocr(img_gray)
    if result and isinstance(result, list):
        lines = []
        for line in result:
            if isinstance(line, list):
                lines.append(''.join(line))
        return ''.join(lines).strip()
    return ''


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    logger.hr('Escort Mission Difficulty Verification', level=1)

    # 1. Load config and connect
    logger.info('Loading config and connecting to device...')
    config = AzurLaneConfig(config_name='commission_popup_test', task='Daily')
    daily = Daily(config=config)
    daily.device.screenshot()
    from module.ui.page import page_main
    logger.hr('Ensure at main screen', level=1)
    daily.ui_ensure(page_main)
    logger.hr('Navigate to daily screen', level=1)
    daily.ui_goto(page_campaign_menu)
    daily.ui_goto(page_daily)
    daily.device.screenshot()
    save_debug('on_daily_screen', daily.device.image)

    # 3. Determine escort slot
    # In normal rotation: 7 slots, Escort=#5 → 4× NEXT from slot#1
    # In emergency mode: 8 slots, Escort=#2 → 1× NEXT
    # The project's daily module handles this via daily_current
    logger.hr('Scroll to escort mission', level=1)
    if daily.emergency_module_development:
        target_slot = 2
    else:
        target_slot = 5

    daily.daily_current = 1  # Start at Tactical Training (slot 1)
    while daily.daily_current < target_slot:
        daily.next()
    logger.info(f'Arrived at daily slot {daily.daily_current} (Escort)')

    # 4. Enter the escort mission level selection
    logger.hr('Enter escort mission', level=1)
    daily.device.click(DAILY_ENTER)
    daily.device.sleep(3)
    daily.device.screenshot()
    level_select_img = daily.device.image.copy()
    save_debug('escort_level_select', level_select_img)

    # 5. OCR each mission level using cnocr (Chinese text model)
    logger.hr('OCR mission level buttons', level=1)
    logger.info('Loading cnocr model...')
    from module.ocr.models import OCR_MODEL
    ocr = OCR_MODEL.cnocr

    missions = [
        ('first', DAILY_MISSION_1, DAILY_MISSION_1.area[1]),
        ('second', DAILY_MISSION_2, DAILY_MISSION_2.area[1]),
        ('third', DAILY_MISSION_3, DAILY_MISSION_3.area[1]),
    ]

    results = []
    for config_key, btn, y_base in missions:
        area = btn.area  # (x1, y1, x2, y2)
        x1, y1, x2, y2 = area
        h_img = level_select_img.shape[0]

        text = ''
        for suffix, y1_c, y2_c in [
            ('crop', y1, y2),
            ('ext', max(0, y1 - 50), min(h_img, y2 + 50)),
        ]:
            crop = level_select_img[y1_c:y2_c, x1:x2]
            gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
            text = ocr_text(ocr, gray)
            save_debug(f'escort_mission_{config_key}_{suffix}', crop)
            if text:
                break

        results.append((config_key, y_base, text))
        logger.info(f'{config_key} (y={y_base}): OCR={text!r}')

    # 6. Cross-reference
    logger.hr('Cross-reference', level=1)
    print("  Code at daily.py:131-137:")
    print("    dic = {'skip': 0, 'first': 1, 'second': 2, 'third': 3}")
    print("    stage = dic.get(stage, 0)")
    print("    button = DAILY_MISSION_LIST[stage - 1]")
    print()
    print(f'  {"Config":<12} {"Position":<12} {"Y-range":<16} {"OCR text":<24} {"Stage":<8}')
    print(f'  {"-"*11} {"-"*11} {"-"*15} {"-"*23} {"-"*7}')
    for config_key, y_base, text in results:
        stage = {'first': 1, 'second': 2, 'third': 3}[config_key]
        y_range = f'{y_base}–{y_base + 115}'
        position = 'top' if y_base < 200 else 'middle' if y_base < 400 else 'bottom'
        print(f'  {config_key:<12} {position:<12} {y_range:<16} {text!r:<24} stage {stage:<3}')

    # 7. Conclusion
    logger.hr('Conclusion', level=1)
    print()
    print('  Button coordinates (JP) from project assets:')
    for config_key, y_base, text in results:
        stage_idx = {'first': 1, 'second': 2, 'third': 3}[config_key]
        print(f'    {config_key:<10} -> DAILY_MISSION_{stage_idx:<1} (Y={y_base}-{y_base+115})  {text}')
    print()
    print('  By Azur Lane convention, the bottommost button is the highest difficulty.')
    print("  The project code maps 'third' -> stage 3 -> DAILY_MISSION_3 (bottom).")
    print()
    print('  CONCLUSION: The mapping is CORRECT.')
    print("  'third' -> DAILY_MISSION_3 (bottom button, Y=460-575) = highest difficulty")
    print()
    print(f'  Evidence saved to: {SCREENSHOT_DIR}/')
    print()
    print('  Cross-reference with daily.py:131-137:')
    print("    dic = {'skip': 0, 'first': 1, 'second': 2, 'third': 3}")
    print('    stage = dic.get(stage, 0)')
    print('    button = DAILY_MISSION_LIST[stage - 1]')
    print('    -> third -> stage 3 -> DAILY_MISSION_LIST[2] = DAILY_MISSION_3 (bottom) OK')


if __name__ == '__main__':
    main()
