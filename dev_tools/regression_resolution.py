"""Offline regression tests for resolution normalization and themed OCR.

Run from the repo root with the ALAS python:

    python dev_tools/regression_resolution.py

The script does not need a device or the real OCR models. It covers:

* direct 16:9 high-res normalization (1600x900 / 1920x1080 / 2560x1440)
* letterboxed frame fallback (16:10 and 21:9)
* raw BGRA screencap decoding to RGB
* themed popup-confirm OCR for both RGB and BGR input
* pause-menu quit OCR for both RGB and BGR input
* native hierarchy coordinate mapping for minitouch / MaaTouch
"""

import os
import sys
import types

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from module.device.method.adb import load_screencap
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


def make_raw_screencap(width, height, rgba_pixels):
    header = np.array([width, height, 1], dtype=np.uint32).tobytes()
    return header + rgba_pixels


def test_load_screencap_decodes_rgba():
    # Raw screencap pixels are RGBA in memory. load_screencap() is the only
    # path that historically converts them back to an RGB-valued array via
    # COLOR_BGRA2BGR; keep this contract stable.
    raw = make_raw_screencap(2, 1, bytes([0, 0, 255, 255, 0, 0, 255, 255]))
    image = load_screencap(raw)
    check('raw screencap shape', image.shape == (1, 2, 3), f'{image.shape}')
    check('raw screencap RGB channel order',
          tuple(image[0, 0]) == (0, 0, 255) and tuple(image[0, 1]) == (0, 0, 255),
          f'{image[0]}')


def test_normalize_direct_16_9_resolutions():
    base = np.zeros((720, 1280, 3), dtype=np.uint8)
    base[200:400, 300:900] = (30, 120, 220)
    for size in ((1600, 900), (1920, 1080), (2560, 1440)):
        native = cv2.resize(base, size, interpolation=cv2.INTER_LANCZOS4)
        norm, area, native_size = normalize_screen(native)
        check(f'direct {size[0]}x{size[1]} shape', norm.shape == (720, 1280), f'{norm.shape}')
        check(f'direct {size[0]}x{size[1]} full area',
              area == (0, 0, size[0], size[1]) and native_size == size,
              f'{area} {native_size}')
        center = norm[360, 640].tolist()
        check(f'direct {size[0]}x{size[1]} center color',
              all(abs(int(a) - int(b)) <= 8 for a, b in zip(center, (30, 120, 220))),
              f'{center}')


def test_normalize_letterbox_fallback():
    content = np.zeros((1080, 1920, 3), dtype=np.uint8)
    content[:] = (40, 80, 160)
    # Black 16:10 bars are detected and cropped.
    frame = np.zeros((1200, 1920, 3), dtype=np.uint8)
    frame[60:1140, :, :] = content
    norm, area, _ = normalize_screen(frame)
    check('16:10 black-bar area', area == (0, 60, 1920, 1140), f'{area}')
    check('16:10 normalized shape', norm.shape == (720, 1280), f'{norm.shape}')

    # Colored 16:10 bars are ambiguous with a real 4:3/16:10 device; the
    # current fallback keeps legacy full-frame stretch.
    frame_gray = np.zeros((1200, 1920, 3), dtype=np.uint8)
    frame_gray[:] = (20, 20, 20)
    frame_gray[60:1140, :, :] = content
    norm_gray, area_gray, _ = normalize_screen(frame_gray)
    check('16:10 colored-bar stretch fallback',
          area_gray == (0, 0, 1920, 1200) and norm_gray.shape[:2] == (720, 1280),
          f'{area_gray} {norm_gray.shape[:2]}')

    # 21:9 frame with gray side bars is unambiguously pillarboxed; use the
    # centered 16:9 crop fallback.
    frame21 = np.zeros((1080, 3440, 3), dtype=np.uint8)
    frame21[:] = (20, 20, 20)
    frame21[:, 760:2680, :] = content
    norm21, area21, _ = normalize_screen(frame21)
    check('21:9 centered 16:9 area', area21 == (760, 0, 2680, 1080), f'{area21}')
    check('21:9 normalized shape', norm21.shape == (720, 1280), f'{norm21.shape}')

    # Genuinely black frame still falls back to full-frame stretch.
    black = np.zeros((1080, 1440, 3), dtype=np.uint8)
    norm3, area3, _ = normalize_screen(black)
    check('black frame stretch fallback',
          area3 == (0, 0, 1440, 1080) and norm3.shape[:2] == (720, 1280),
          f'{area3} {norm3.shape[:2]}')


class FakeOcrModel:
    def __init__(self, text):
        self.text = list(text)

    def ocr_for_single_line(self, image):
        if image is None or not np.any(image):
            return []
        return list(self.text)


def make_confirm_image(order='RGB'):
    image = np.zeros((180, 320, 3), dtype=np.uint8)
    image[:] = (25, 25, 25)
    # Blue confirm button, RGB order.
    cv2.rectangle(image, (120, 60), (260, 120), (139, 172, 215), -1)
    cv2.putText(image, 'OK', (155, 102), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2)
    if order == 'BGR':
        image = cv2.cvtColor(image, cv2.COLOR_RGB2BGR)
    return image


def install_fake_ocr(text):
    import module.ocr.models as models
    models.OCR_MODEL = types.SimpleNamespace(
        azur_lane=FakeOcrModel(text),
        cnocr=FakeOcrModel(text),
    )


def test_crop_native_working_area_letterbox():
    from module.ocr.themed import crop_native_working_area

    content = np.zeros((1080, 1920, 3), dtype=np.uint8)
    content[:] = (40, 80, 160)
    native = np.zeros((1200, 1920, 3), dtype=np.uint8)
    native[60:1140, :, :] = content
    device = types.SimpleNamespace(
        image_native=native,
        screen_area=(0, 60, 1920, 1140),
    )
    image, sx, sy = crop_native_working_area(device, (0, 0, 1280, 720))
    check('native letterbox crop shape', image.shape == (1080, 1920, 3), f'{image.shape}')
    check('native letterbox crop scale', abs(sx - 1.5) < 1e-6 and abs(sy - 1.5) < 1e-6,
          f'{(sx, sy)}')
    check('native letterbox crop content color',
          tuple(image[540, 960]) == (40, 80, 160), f'{image[540, 960]}')


def test_themed_popup_ocr_rgb_and_bgr():
    import module.config.server as server
    server.server = 'en'
    install_fake_ocr('OK')

    from module.handler import info_handler
    from module.handler.info_handler import InfoHandler

    for order in ('RGB', 'BGR'):
        image = make_confirm_image(order)
        area = (0, 0, image.shape[1], image.shape[0])
        old_area = info_handler.POPUP_CONFIRM_OCR_AREA
        info_handler.POPUP_CONFIRM_OCR_AREA = area
        try:
            clicks = []
            obj = object.__new__(InfoHandler)
            obj._ocr_confirm_last = {}
            obj.device = types.SimpleNamespace(image=image, click=lambda b: clicks.append(b.button))
            ok = obj.handle_popup_confirm_ocr(order) is True and len(clicks) == 1
            inside = False
            if clicks:
                x1, y1, x2, y2 = clicks[0]
                inside = 110 <= x1 < x2 <= 270 and 50 <= y1 < y2 <= 130
            check(f'popup confirm OCR {order}', ok and inside, f'{ok} {clicks}')
        finally:
            info_handler.POPUP_CONFIRM_OCR_AREA = old_area


def test_quit_ocr_rgb_and_bgr():
    import module.config.server as server
    server.server = 'en'
    install_fake_ocr('GIVEUP')

    import module.combat.combat as combat_mod
    from module.combat.combat import Combat

    for order in ('RGB', 'BGR'):
        image = make_confirm_image(order)
        old_area = combat_mod.QUIT_OCR_AREA
        combat_mod.QUIT_OCR_AREA = types.SimpleNamespace(area=(0, 0, image.shape[1], image.shape[0]))
        try:
            clicks = []
            obj = object.__new__(Combat)
            obj.device = types.SimpleNamespace(image=image, click=lambda b: clicks.append(b.button))
            ok = obj._ocr_detect_quit() is True and len(clicks) == 1
            check(f'pause quit OCR {order}', ok, f'{ok} {clicks}')
        finally:
            combat_mod.QUIT_OCR_AREA = old_area


def test_popup_ocr_after_high_res_normalization():
    import module.config.server as server
    server.server = 'en'
    install_fake_ocr('OK')

    from module.handler import info_handler
    from module.handler.info_handler import InfoHandler

    base = make_confirm_image('RGB')
    for size in ((1600, 900), (1920, 1080), (2560, 1440)):
        native = cv2.resize(base, size, interpolation=cv2.INTER_LANCZOS4)
        norm, _, _ = normalize_screen(native)
        old_area = info_handler.POPUP_CONFIRM_OCR_AREA
        info_handler.POPUP_CONFIRM_OCR_AREA = (0, 0, norm.shape[1], norm.shape[0])
        try:
            clicks = []
            obj = object.__new__(InfoHandler)
            obj._ocr_confirm_last = {}
            obj.device = types.SimpleNamespace(
                image=norm,
                image_native=native,
                screen_area=(0, 0, size[0], size[1]),
                click=lambda b: clicks.append(b.button),
            )
            ok = obj.handle_popup_confirm_ocr(str(size)) is True and len(clicks) == 1
            inside = False
            if clicks:
                x1, y1, x2, y2 = clicks[0]
                inside = 0 <= x1 < x2 <= 1280 and 0 <= y1 < y2 <= 720
            check(f'popup OCR native {size[0]}x{size[1]}', ok and inside, f'{ok} {clicks}')
        finally:
            info_handler.POPUP_CONFIRM_OCR_AREA = old_area


def test_hierarchy_native_to_720p_mapping():
    from module.device.control import Control

    obj = object.__new__(Control)
    obj.screen_area = (0, 0, 2560, 1440)
    x, y = obj._hierarchy_native_to_720p(1280, 720)
    check('hierarchy native -> 720p direct', (x, y) == (640, 360), f'{(x, y)}')

    obj.config = types.SimpleNamespace(Emulator_ControlMethod='minitouch')
    obj.screen_size = (2560, 1440)
    mapped = obj._native_coord(640, 360)
    check('hierarchy minitouch remap', mapped == (640, 360), f'{mapped}')

    obj.screen_area = (0, 60, 1920, 1140)
    obj.screen_size = (1920, 1200)
    x, y = obj._hierarchy_native_to_720p(960, 600)
    check('hierarchy native -> 720p letterbox', (x, y) == (640, 360), f'{(x, y)}')


def main():
    test_load_screencap_decodes_rgba()
    test_normalize_direct_16_9_resolutions()
    test_normalize_letterbox_fallback()
    test_crop_native_working_area_letterbox()
    test_themed_popup_ocr_rgb_and_bgr()
    test_quit_ocr_rgb_and_bgr()
    test_popup_ocr_after_high_res_normalization()
    test_hierarchy_native_to_720p_mapping()

    print()
    print(f'RESULT: {PASS} passed, {FAIL} failed')
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
