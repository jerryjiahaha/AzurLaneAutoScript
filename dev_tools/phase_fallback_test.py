"""Harness: Button._phase_fallback wiring on the drifted check templates.

Self-contained: uses repo assets only (full 720p frames) plus a synthetic
"drifted render" (Gaussian blur) that pushes CCOEFF into the drift band,
mirroring the real theme/hi-res rendering difference. The phase fallback
must accept the drifted true frames and reject unrelated screens.

Run from the repo root:  ./toolkit/python.exe dev_tools/phase_fallback_test.py
"""
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import module.config.server as server
server.server = 'jp'

from module.ui.assets import MUNITIONS_CHECK, PRIVATE_QUARTERS_CHECK
from module.private_quarters.assets import PRIVATE_QUARTERS_SHOP_CHECK
from module.daily.assets import DAILY_SKIP

ITEMS = [
    ('PRIVATE_QUARTERS_CHECK', PRIVATE_QUARTERS_CHECK,
     'assets/jp/ui/PRIVATE_QUARTERS_CHECK.png'),
    ('MUNITIONS_CHECK', MUNITIONS_CHECK,
     'assets/jp/ui/MUNITIONS_CHECK.png'),
    ('PRIVATE_QUARTERS_SHOP_CHECK', PRIVATE_QUARTERS_SHOP_CHECK,
     'assets/jp/private_quarters/PRIVATE_QUARTERS_SHOP_CHECK.png'),
    ('DAILY_SKIP', DAILY_SKIP,
     'assets/jp/daily/DAILY_SKIP.png'),
]

# Unrelated screens: repo assets from other flows (the element is absent).
FALSE_SCREENS = {
    'PRIVATE_QUARTERS_CHECK': ['assets/jp/daily/DAILY_SKIP.png',
                               'assets/jp/tactical/TACTICAL_CLASS_CONFIRM.png'],
    'MUNITIONS_CHECK': ['assets/jp/ui/PRIVATE_QUARTERS_CHECK.png',
                        'assets/jp/daily/DAILY_SKIP.png'],
    'PRIVATE_QUARTERS_SHOP_CHECK': ['assets/jp/ui/PRIVATE_QUARTERS_CHECK.png',
                                    'assets/jp/daily/DAILY_SKIP.png'],
    'DAILY_SKIP': ['assets/jp/ui/PRIVATE_QUARTERS_CHECK.png',
                   'assets/jp/tactical/TACTICAL_CLASS_CONFIRM.png'],
}


def drift(frame):
    """Synthetic drifted render: Gaussian blur shifts CCOEFF into the 0.5-0.85
    drift band while phase correlation (amplitude-insensitive) stays high."""
    return cv2.GaussianBlur(frame, (7, 7), 2.0)


def read(path):
    return cv2.cvtColor(cv2.imread(path), cv2.COLOR_BGR2RGB)


def run(button, screen, offset=30, similarity=0.85):
    return button.match_luma(screen, offset=offset, similarity=similarity)


def main():
    failures = 0
    print('=== TRUE screens: fast path (un-drifted asset frame) ===')
    for name, button, asset_path in ITEMS:
        button.resource_release()  # real template from file
        got = run(button, read(asset_path))
        ok = got is True
        failures += not ok
        print(f'  {name:32s} fast path: {got} {"OK" if ok else "FAIL"}')

    print('=== TRUE screens: drifted render (phase fallback must accept) ===')
    for name, button, asset_path in ITEMS:
        button.resource_release()
        got = run(button, drift(read(asset_path)))
        ok = got is True
        failures += not ok
        print(f'  {name:32s} drifted: {got} {"OK" if ok else "FAIL"}')

    print('=== FALSE screens (unrelated assets must reject) ===')
    for name, button, asset_path in ITEMS:
        button.resource_release()
        for sl in FALSE_SCREENS[name]:
            got = run(button, read(sl))
            ok = got is False
            failures += not ok
            print(f'  {name:32s} vs {sl.split(chr(47))[-1]:32s}: {got} {"OK" if ok else "FAIL"}')

    print()
    print('RESULT:', 'PASS' if failures == 0 else f'{failures} FAILURES')
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
