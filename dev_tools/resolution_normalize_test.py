# Verification for arbitrary-resolution normalization and coordinate mapping.
# Self-contained: uses a synthetic pattern, no game captures.
# Run from the repo root:  ./toolkit/python.exe dev_tools/resolution_normalize_test.py
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cv2
import numpy as np

from module.device.screenshot import normalize_screen

PASS = 0
FAIL = 0


def check(name, cond, detail=''):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f'PASS  {name}')
    else:
        FAIL += 1
        print(f'FAIL  {name}  {detail}')


def synthetic_base():
    """Deterministic 1280x720 test pattern: gradients + shapes + noise."""
    rng = np.random.RandomState(1)
    base = np.zeros((720, 1280, 3), dtype=np.uint8)
    yy, xx = np.mgrid[0:720, 0:1280]
    base[..., 0] = (xx * 255 // 1280).astype(np.uint8)
    base[..., 1] = (yy * 255 // 720).astype(np.uint8)
    base[..., 2] = rng.randint(0, 256, (720, 1280)).astype(np.uint8)
    cv2.rectangle(base, (100, 100), (600, 500), (255, 255, 255), -1)
    cv2.circle(base, (900, 400), 120, (0, 255, 255), -1)
    cv2.line(base, (0, 700), (1280, 300), (255, 128, 0), 3)
    return base


# ---- letterboxed non-16:9 frame -------------------------------------------
base = synthetic_base()
content = cv2.resize(base, (1920, 1080), interpolation=cv2.INTER_LANCZOS4)
frame = np.zeros((1200, 1920, 3), dtype=np.uint8)   # 1920x1200 (16:10), 60px bars
frame[60:1140, :, :] = content
norm, area, native = normalize_screen(frame)
check('letterbox area detected', area == (0, 60, 1920, 1140), f'area={area}')
check('letterbox output 1280x720', norm.shape[:2] == (720, 1280), f'{norm.shape}')
diff = np.abs(norm.astype(np.int16) - base.astype(np.int16))
check('letterbox crop fidelity', diff.mean() < 15, f'mean={diff.mean():.1f}')

# side-bar letterbox (21:9 window, 16:9 game centered)
frame_21 = np.zeros((1080, 3440, 3), dtype=np.uint8)
frame_21[:, 760:2680, :] = content  # 3440x1080, 16:9 content 1920x1080 centered (760px bars)
norm21, area21, _ = normalize_screen(frame_21)
check('side-bar letterbox area', area21 == (760, 0, 2680, 1080), f'{area21}')
check('side-bar output 1280x720', norm21.shape[:2] == (720, 1280))

# ---- direct 16:9 path ------------------------------------------------------
frame2 = cv2.resize(base, (2560, 1440), interpolation=cv2.INTER_LANCZOS4)
norm2, area2, native2 = normalize_screen(frame2)
check('16:9 direct area = full', area2 == (0, 0, 2560, 1440), f'{area2}')
check('16:9 output 1280x720', norm2.shape[:2] == (720, 1280))
check('16:9 identity at 1280x720', normalize_screen(base)[0] is base)

# ---- degenerate guard ------------------------------------------------------
black = np.zeros((1080, 1440, 3), dtype=np.uint8)
norm3, area3, _ = normalize_screen(black)
check('black frame stretch fallback', area3 == (0, 0, 1440, 1080) and norm3.shape[:2] == (720, 1280),
      f'{area3} {norm3.shape[:2]}')

# ---- coordinate mapping through the content area ---------------------------
class Stub:
    screen_area = (0, 60, 1920, 1140)
    screen_size = (1920, 1200)


def native_coord(stub, x, y):
    x1, y1, x2, y2 = stub.screen_area
    return int(x1 + x * (x2 - x1) / 1280), int(y1 + y * (y2 - y1) / 720)


def minitouch_coord(stub, x, y):
    x1, y1, x2, y2 = stub.screen_area
    w, h = stub.screen_size
    return int((x1 + x * (x2 - x1) / 1280) * 1280 / w), int((y1 + y * (y2 - y1) / 720) * 720 / h)


check('coord round-trip (640,360) -> native (960,600)', native_coord(Stub(), 640, 360) == (960, 600))
check('minitouch remap (640,360) -> full-720p (640,360)',
      minitouch_coord(Stub(), 640, 360) == (640, 360))
check('corner mapping (0,0) -> content top-left (0,60)', native_coord(Stub(), 0, 0) == (0, 60))
check('corner mapping (1280,720) -> content bottom-right (1920,1140)',
      native_coord(Stub(), 1280, 720) == (1920, 1140))

print()
print(f'RESULT: {PASS} passed, {FAIL} failed')
raise SystemExit(1 if FAIL else 0)
