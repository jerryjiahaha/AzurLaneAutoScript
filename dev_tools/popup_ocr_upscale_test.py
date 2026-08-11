"""Harness: handle_popup_confirm_ocr with the 3x label upscale.

Self-contained: uses repo assets only (full 720p frames, no captures).
Positive: TACTICAL_CLASS_SETTLE carries the blue 定 confirm button.
Negatives: screens without a confirm popup.
Run from the repo root:  ./toolkit/python.exe dev_tools/popup_ocr_upscale_test.py
"""
import os
import sys
import types

import cv2

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import module.config.server as server
server.server = 'jp'

from module.handler.info_handler import InfoHandler

POSITIVES = [
    ('settle-popup', 'assets/jp/tactical/TACTICAL_CLASS_SETTLE.png',
     (330, 460, 960, 560)),
]
NEGATIVES = [
    ('pq-page', 'assets/jp/ui/PRIVATE_QUARTERS_CHECK.png'),
    ('daily-map', 'assets/jp/daily/DAILY_SKIP.png'),
    ('tactical-confirm', 'assets/jp/tactical/TACTICAL_CLASS_CONFIRM.png'),
]


def make_harness(screen, clicks):
    self = object.__new__(InfoHandler)
    image = cv2.cvtColor(cv2.imread(screen), cv2.COLOR_BGR2RGB)
    self.device = types.SimpleNamespace(
        image=image,
        click=lambda b: clicks.append(b.button),
    )
    self._ocr_confirm_last = {}
    return self


def main():
    failures = 0
    clicks = []
    print('=== POSITIVES (must return True and click inside the popup band) ===')
    for name, screen, band in POSITIVES:
        clicks.clear()
        h = make_harness(screen, clicks)
        got = h.handle_popup_confirm_ocr(name)
        ok = got is True and len(clicks) == 1
        if ok:
            cx1, cy1, cx2, cy2 = clicks[0]
            ok = band[0] <= cx1 < cx2 <= band[2] and band[1] <= cy1 < cy2 <= band[3]
        failures += not ok
        print(f'  {name:20s} True+click-in-band: {got}/{len(clicks)} {"OK" if ok else "FAIL"}')

    print('=== NEGATIVES (must return False, no clicks) ===')
    for name, screen in NEGATIVES:
        clicks.clear()
        h = make_harness(screen, clicks)
        got = h.handle_popup_confirm_ocr(name)
        ok = got is False and len(clicks) == 0
        failures += not ok
        print(f'  {name:20s} False/0-clicks: {got}/{len(clicks)} {"OK" if ok else "FAIL"}')

    print()
    print('RESULT:', 'PASS' if failures == 0 else f'{failures} FAILURES')
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
