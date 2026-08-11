"""Harness: handle_popup_confirm_ocr with the 3x label upscale.

Positive: the SHOPONCE stuck frame (blue buy-confirm button, label reads 定
at 3-4x but garbled at 1x) plus the original gacha popup positives.
Negative: screens without a confirm popup.
"""
import os
import sys
import types

import cv2

sys.path.insert(0, os.getcwd())

import module.config.server as server
server.server = 'jp'

from module.handler.info_handler import InfoHandler, POPUP_CONFIRM_OCR_AREA
from module.base.utils import crop

POSITIVES = [
    ('SHOPONCE-stuck', 'log/error/1786461873079/2026-08-11_23-24-32-816610.png',
     (330, 460, 960, 560)),
    ('gacha-stuck', 'log/error/1786117802351/2026-08-07_23-50-01-687464.png',
     (330, 460, 960, 560)),
    ('pq-2', 'screenshots/bad_case_skill_learn/MuMu-20260807-001756-403.png',
     (330, 460, 960, 560)),
]
NEGATIVES = [
    ('AWAKEN', 'log/error/1786377149686/2026-08-10_23-52-25-802555.png'),
    ('PQ-shop', 'log/error/1786376616963/2026-08-10_23-43-34-743719.png'),
    ('DAILY', 'log/error/1786377817002/2026-08-11_00-03-36-767474.png'),
]


def make_harness(screen, clicks):
    self = object.__new__(InfoHandler)
    image = cv2.cvtColor(cv2.imread(screen), cv2.COLOR_BGR2RGB)
    if image.shape[1] > 1280:
        # raw 2560x1440 captures -> 720p working space (LANCZOS4, same as the pipeline)
        image = cv2.resize(image, (1280, 720), interpolation=cv2.INTER_LANCZOS4)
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
