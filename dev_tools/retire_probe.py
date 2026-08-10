"""retire_probe.py — verify phase_fallback fixes COMMON_SHIP_FILTER_* drift (Issue A).

Regression harness for the 2026-08-13 retirement failure (log/error/1786554314838):
on the JP client the dock favourite toggle templates (COMMON_SHIP_FILTER_ENABLE /
COMMON_SHIP_FILTER_DISABLE) render drifted (CCOEFF 0.68/0.78 < 0.85 appear threshold),
so Switch.get() (module/ui/switch.py) always returned 'unknown' and Switch.set()
clicked the toggle forever -> GameTooManyClickError.

With phase_fallback=True the drift-band matches are re-verified via Fourier phase
correlation (accepted when response >= 0.7): resting-state toggle frames match,
the press-state frame (render genuinely differs, cc below the 0.5 floor) and
unrelated screens stay rejected. offset=0 mirrors the exact `appear()` path that
Switch.get() uses for DOCK_FAVOURITE (module/retire/dock.py:18-20).

Run from repo root:  ./toolkit/python.exe dev_tools/retire_probe.py
"""
import os
import sys

sys.path.insert(0, os.getcwd())

import cv2

import module.config.server as server
server.server = 'jp'

from module.retire.assets import COMMON_SHIP_FILTER_ENABLE, COMMON_SHIP_FILTER_DISABLE

PASS = 0
FAIL = 0

FRAME_DIR = 'log/error/1786554314838'
# 01-05-14-371433 is the press/highlight state of the toggle (sim 0.28/0.31,
# below the 0.5 phase-fallback floor) — the button is genuinely not present.
PRESS_STATE = '2026-08-13_01-05-14-371433.png'
# Full-size unrelated screens (daily/tactical/dockless pages).
NEGATIVES = [
    'log/compare/old_PRIVATE_QUARTERS_CHECK.png',
    'log/compare/old_MUNITIONS_CHECK.png',
    'log/compare/old_DAILY_SKIP.png',
    'log/compare/old_template.png',
    'log/compare/now.png',
    'log/compare/current_tactical.png',
]


def check(name, cond, detail=''):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f'PASS  {name}')
    else:
        FAIL += 1
        print(f'FAIL  {name}  {detail}')


def load_rgb(path):
    return cv2.cvtColor(cv2.imread(path), cv2.COLOR_BGR2RGB)


def main():
    frames = sorted(os.listdir(FRAME_DIR))
    frames = [f for f in frames if f.endswith('.png')]
    if len(frames) != 5:
        check('found 5 error frames', False, f'found {len(frames)}: {frames}')
        return 1
    images = {f: load_rgb(os.path.join(FRAME_DIR, f)) for f in frames}

    buttons = {
        'COMMON_SHIP_FILTER_ENABLE': COMMON_SHIP_FILTER_ENABLE,
        'COMMON_SHIP_FILTER_DISABLE': COMMON_SHIP_FILTER_DISABLE,
    }

    # --- Pre-fix evidence: without fallback nothing matches (the 'unknown' repro).
    for name, btn in buttons.items():
        btn.phase_fallback = False
        btn._match_init = False
        results = {f: btn.match(images[f], offset=0, similarity=0.85) for f in frames}
        check(f'pre-fix: {name} matches no error frame (reproduces "unknown")',
              not any(results.values()), f'{results}')
        check(f'pre-fix: {name} matches no unrelated screen',
              all(not btn.match(load_rgb(f), offset=0, similarity=0.85) for f in NEGATIVES))

    # --- Post-fix: real assets (phase_fallback=True baked in module/retire/assets.py).
    resting = [f for f in frames if f != PRESS_STATE]
    for name, btn in buttons.items():
        btn.phase_fallback = True
        btn._match_init = False
        results = {f: btn.match(images[f], offset=0, similarity=0.85) for f in frames}
        check(f'fix: {name} matches all 4 resting toggle frames',
              all(results[f] for f in resting), f'{results}')
        check(f'fix: {name} rejects press-state frame ({PRESS_STATE})',
              not results[PRESS_STATE], f'{results}')
        check(f'fix: {name} rejects all unrelated screens',
              all(not btn.match(load_rgb(f), offset=0, similarity=0.85) for f in NEGATIVES))

    print()
    print(f'RESULT: {PASS} passed, {FAIL} failed')
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
