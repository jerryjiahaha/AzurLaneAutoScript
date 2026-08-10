"""Harness: verify Button._phase_fallback wiring on the 4 drifted check templates.

Runs the REAL Button.match_luma with:
  - the OLD (pre-refresh) asset forced as the template -> drift band -> phase
    fallback decides (expect True on the element's own screen, False elsewhere)
  - the CURRENT (refreshed) asset -> CCOEFF fast path (expect True unchanged)

Usage: ./toolkit/python.exe dev_tools/phase_fallback_test.py
"""
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.getcwd())

import module.config.server as server
server.server = 'jp'

from module.base.utils import crop, rgb2luma, load_image
from module.ui.assets import MUNITIONS_CHECK, PRIVATE_QUARTERS_CHECK
from module.private_quarters.assets import PRIVATE_QUARTERS_SHOP_CHECK
from module.daily.assets import DAILY_SKIP

ITEMS = [
    ('PRIVATE_QUARTERS_CHECK', PRIVATE_QUARTERS_CHECK,
     'log/compare/old_PRIVATE_QUARTERS_CHECK.png',
     'log/error/1785689695392/2026-08-03_00-54-54-732874.png'),
    ('MUNITIONS_CHECK', MUNITIONS_CHECK,
     'log/compare/old_MUNITIONS_CHECK.png',
     'log/error/1785686304258/2026-08-02_23-58-23-569751.png'),
    ('PRIVATE_QUARTERS_SHOP_CHECK', PRIVATE_QUARTERS_SHOP_CHECK,
     'log/compare/old_PRIVATE_QUARTERS_SHOP_CHECK.png',
     'log/error/1786376616963/2026-08-10_23-43-36-698294.png'),
    ('DAILY_SKIP', DAILY_SKIP,
     'log/compare/old_DAILY_SKIP.png',
     'log/error/1786377817002/2026-08-11_00-03-36-767474.png'),
]

# Unrelated screens per template (each template's OWN true screen is excluded).
FALSE_SCREENS = {
    'PRIVATE_QUARTERS_CHECK': [('PQ-shop', 'log/error/1786376616963/2026-08-10_23-43-34-743719.png'),
                               ('AWAKEN', 'log/error/1786377149686/2026-08-10_23-52-25-802555.png'),
                               ('GACHA', 'log/error/1786117802351/2026-08-07_23-50-01-687464.png')],
    'MUNITIONS_CHECK': [('PQ-shop', 'log/error/1786376616963/2026-08-10_23-43-34-743719.png'),
                        ('AWAKEN', 'log/error/1786377149686/2026-08-10_23-52-25-802555.png'),
                        ('GACHA', 'log/error/1786117802351/2026-08-07_23-50-01-687464.png')],
    'PRIVATE_QUARTERS_SHOP_CHECK': [('AWAKEN', 'log/error/1786377149686/2026-08-10_23-52-25-802555.png'),
                                    ('GACHA', 'log/error/1786117802351/2026-08-07_23-50-01-687464.png'),
                                    ('DAILY', 'log/error/1786377817002/2026-08-11_00-03-36-767474.png')],
    'DAILY_SKIP': [('PQ-shop', 'log/error/1786376616963/2026-08-10_23-43-34-743719.png'),
                   ('AWAKEN', 'log/error/1786377149686/2026-08-10_23-52-25-802555.png'),
                   ('GACHA', 'log/error/1786117802351/2026-08-07_23-50-01-687464.png')],
}


def load_old_luma(name, area):
    full = cv2.cvtColor(cv2.imread(f'log/compare/old_{name}.png'), cv2.COLOR_BGR2RGB)
    return rgb2luma(crop(full, area))


def load_old_rgb(name, area):
    full = cv2.cvtColor(cv2.imread(f'log/compare/old_{name}.png'), cv2.COLOR_BGR2RGB)
    return crop(full, area)


def force_rgb_template(button, rgb):
    button._match_init = True
    button.image = rgb


def force_template(button, luma):
    """Replace the button's luma template with `luma` (prevent file reload)."""
    button._match_luma_init = True
    button.image_luma = luma


def run(button, screen, offset=30, similarity=0.85):
    img = cv2.cvtColor(cv2.imread(screen), cv2.COLOR_BGR2RGB)
    return button.match_luma(img, offset=offset, similarity=similarity)


def main():
    failures = 0
    print('=== COLOR match() path (the runtime appear() path) ===')
    for name, button, old_path, true_screen in ITEMS:
        force_rgb_template(button, load_old_rgb(name, button.area))
        got = run(button, true_screen)  # uses match() (offset=30)
        ok = got is True
        failures += not ok
        print(f'  {name:32s} match() old-asset on true screen: {got} {"OK" if ok else "FAIL"}')

    print('=== luma match_luma() path ===')
    for name, button, old_path, true_screen in ITEMS:
        force_template(button, load_old_luma(name, button.area))
        got = button.match_luma(cv2.cvtColor(cv2.imread(true_screen), cv2.COLOR_BGR2RGB), offset=30)
        ok = got is True
        failures += not ok
        print(f'  {name:32s} match_luma() old-asset on true screen: {got} {"OK" if ok else "FAIL"}')

    print('=== TRUE screens (current asset -> CCOEFF fast path) ===')
    for name, button, old_path, true_screen in ITEMS:
        button.resource_release()
        got = run(button, true_screen)
        ok = got is True
        failures += not ok
        print(f'  {name:32s} current-asset on true screen: {got} {"OK" if ok else "FAIL"}')

    print('=== FALSE screens (old asset -> must reject) ===')
    for name, button, old_path, true_screen in ITEMS:
        force_rgb_template(button, load_old_rgb(name, button.area))
        for sl, screen in FALSE_SCREENS[name]:
            got = run(button, screen)
            ok = got is False
            failures += not ok
            print(f'  {name:32s} match() vs {sl:8s}: {got} {"OK" if ok else "FAIL"}')

    print()
    print('RESULT:', 'PASS' if failures == 0 else f'{failures} FAILURES')
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
