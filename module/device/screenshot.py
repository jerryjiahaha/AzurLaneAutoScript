import os
import time
from collections import deque
from datetime import datetime

import cv2
import numpy as np
from PIL import Image

from module.base.decorator import cached_property
from module.base.timer import Timer
from module.base.utils import get_color, image_size, limit_in, save_image
from module.device.method.adb import Adb
from module.device.method.ascreencap import AScreenCap
from module.device.method.droidcast import DroidCast
from module.device.method.ldopengl import LDOpenGL
from module.device.method.nemu_ipc import NemuIpc
from module.device.method.scrcpy import Scrcpy
from module.device.method.wsa import WSA
from module.exception import RequestHumanTakeover, ScriptError
from module.logger import logger


def _detect_content_area(image, black_threshold=8):
    """Find the letterboxed content area (the non-black region) of a frame.

    Emulators render the game's 16:9 output centered on the window with black
    bars for other aspect ratios; the bars are pure black while even dark game
    scenes average well above the threshold.

    Returns:
        tuple[int, int, int, int]: (x1, y1, x2, y2) content box in native px.
    """
    height, width = image.shape[:2]
    row = image.mean(axis=(1, 2))
    col = image.mean(axis=(0, 2))
    top = 0
    while top < height and row[top] < black_threshold:
        top += 1
    bottom = height
    while bottom > top and row[bottom - 1] < black_threshold:
        bottom -= 1
    left = 0
    while left < width and col[left] < black_threshold:
        left += 1
    right = width
    while right > left and col[right - 1] < black_threshold:
        right -= 1
    return left, top, right, bottom


def _is_16_9_area(area):
    """True when an area is close enough to the 16:9 working aspect."""
    x1, y1, x2, y2 = area
    width, height = x2 - x1, y2 - y1
    if width <= 0 or height <= 0:
        return False
    return abs(width / height - 16 / 9) <= 0.02


def _centered_16_9_area(width, height):
    """Largest centered 16:9 crop inside a landscape frame.

    Used as a safer fallback than stretching the whole frame when letterbox
    detection cannot find pure black bars (colored window borders, dark
    screens).
    """
    if width / height > 16 / 9:
        crop_w = min(width, round(height * 16 / 9))
        crop_h = height
    else:
        crop_w = width
        crop_h = min(height, round(width * 9 / 16))
    x1 = (width - crop_w) // 2
    y1 = (height - crop_h) // 2
    return x1, y1, x1 + crop_w, y1 + crop_h


def normalize_screen(image):
    """Normalize any frame to the 1280x720 working space.

    Uniform 16:9 frames are downscaled directly; other aspect ratios are
    cropped to their letterboxed 16:9 content area (detected by black bars)
    before downscaling. If black-bar detection fails, ultrawide landscape
    frames fall back to the largest centered 16:9 crop; taller frames and
    genuinely degenerate frames keep the previous stretch fallback.

    Returns:
        (np.ndarray, tuple, tuple): (normalized image, content area in native
        pixels (x1, y1, x2, y2) as captured, native size of the original
        frame).
    """
    width, height = image_size(image)
    native = (width, height)
    if (width, height) == (1280, 720):
        return image, (0, 0, 1280, 720), native
    long_side, short_side = max(width, height), min(width, height)
    if abs(long_side / short_side - 16 / 9) <= 0.01:
        area = (0, 0, width, height)
    else:
        area = _detect_content_area(image)
    ax1, ay1, ax2, ay2 = area
    if (ax2 - ax1) < 32 or (ay2 - ay1) < 32 or (ax2 - ax1) * (ay2 - ay1) < 0.1 * width * height:
        # Degenerate detection; stretch the whole frame so the coordinate
        # space stays consistent.
        area = (0, 0, width, height)
    elif not _is_16_9_area(area):
        # Black-bar detection returned the full frame for a non-16:9 image.
        # Ultrawide windows are almost always pillarboxed; a centered 16:9
        # crop preserves the game aspect. Taller-than-16:9 windows may be
        # real 4:3/16:10 devices, so keep the legacy stretch fallback there.
        if width > height and width / height > 16 / 9 + 0.02:
            area = _centered_16_9_area(width, height)
        else:
            area = (0, 0, width, height)
    ax1, ay1, ax2, ay2 = area
    content = image[ay1:ay2, ax1:ax2]
    target = (1280, 720) if width > height else (720, 1280)
    return cv2.resize(content, target, interpolation=cv2.INTER_LANCZOS4), area, native


class Screenshot(Adb, WSA, DroidCast, AScreenCap, Scrcpy, NemuIpc, LDOpenGL):
    _screen_size_checked = False
    _screen_black_checked = False
    _minicap_uninstalled = False
    _screenshot_interval = Timer(0.1)
    _last_save_time = {}
    image: np.ndarray
    image_native = None

    @cached_property
    def screenshot_methods(self):
        return {
            'ADB': self.screenshot_adb,
            'ADB_nc': self.screenshot_adb_nc,
            'uiautomator2': self.screenshot_uiautomator2,
            'aScreenCap': self.screenshot_ascreencap,
            'aScreenCap_nc': self.screenshot_ascreencap_nc,
            'DroidCast': self.screenshot_droidcast,
            'DroidCast_raw': self.screenshot_droidcast_raw,
            'scrcpy': self.screenshot_scrcpy,
            'nemu_ipc': self.screenshot_nemu_ipc,
            'ldopengl': self.screenshot_ldopengl,
        }

    @cached_property
    def screenshot_method_override(self) -> str:
        return ''

    def screenshot(self):
        """
        Returns:
            np.ndarray:
        """
        self._screenshot_interval.wait()
        self._screenshot_interval.reset()

        for _ in range(2):
            if self.screenshot_method_override:
                method = self.screenshot_method_override
            else:
                method = self.config.Emulator_ScreenshotMethod
            method = self.screenshot_methods.get(method, self.screenshot_adb)
            native = method()
            self.image, self._screen_area, self._screen_size = normalize_screen(native)

            if self.config.Emulator_ScreenshotDedithering:
                # This will take 40-60ms
                cv2.fastNlMeansDenoising(self.image, self.image, h=17, templateWindowSize=1, searchWindowSize=2)
            self.image = self._handle_orientated_image(self.image)
            # Keep the raw capture for native-resolution OCR. It is not rotated;
            # crop_native_working_area() only uses it when orientation == 0 to
            # avoid double-rotating methods that already handle orientation.
            self.image_native = native

            if self.config.Error_SaveError:
                self.screenshot_deque.append({'time': datetime.now(), 'image': self.image})

            self.error_tracker.on_screenshot(self.image, device=self)

            if self.check_screen_size() and self.check_screen_black():
                break
            else:
                continue

        return self.image

    @cached_property
    def error_tracker(self):
        from module.debug.error_tracker import ErrorTracker
        return ErrorTracker()

    @property
    def has_cached_image(self):
        return hasattr(self, 'image') and self.image is not None

    @property
    def screen_size(self):
        """Native size of the latest captured frame, in landscape orientation.

        Returns:
            tuple[int, int]: (width, height) of the device screen in native
            pixels, e.g. (1920, 1080). Falls back to (1280, 720) when no
            screenshot has been captured yet.
        """
        width, height = getattr(self, '_screen_size', (1280, 720))
        if height > width:
            # Recorded frame was portrait; report the landscape orientation
            return height, width
        return width, height

    @property
    def screen_area(self):
        """Content area of the latest captured frame in native pixels,
        landscape orientation: (x1, y1, x2, y2).

        For a letterboxed frame this is the 16:9 game area inside the black
        bars; click coordinates map through it. Falls back to the full
        1280x720 frame when no screenshot has been captured yet.
        """
        x1, y1, x2, y2 = getattr(self, '_screen_area', (0, 0, 1280, 720))
        if (x2 - x1) >= (y2 - y1):
            return x1, y1, x2, y2
        # Stored pre-rotation portrait area; map to landscape per orientation
        raw_w, raw_h = getattr(self, '_screen_size', (1280, 720))
        if self.orientation == 1:  # ROTATE_90_COUNTERCLOCKWISE
            return raw_h - y2, x1, raw_h - y1, x2
        if self.orientation == 3:  # ROTATE_90_CLOCKWISE
            return y1, raw_w - x2, y2, raw_w - x1
        return x1, y1, x2, y2

    def _handle_orientated_image(self, image):
        """
        Args:
            image (np.ndarray):

        Returns:
            np.ndarray:
        """
        width, height = image_size(image)
        if width == 1280 and height == 720:
            return image

        # Rotate screenshots only when they're not 1280x720
        if self.orientation == 0:
            pass
        elif self.orientation == 1:
            image = cv2.rotate(image, cv2.ROTATE_90_COUNTERCLOCKWISE)
        elif self.orientation == 2:
            image = cv2.rotate(image, cv2.ROTATE_180)
        elif self.orientation == 3:
            image = cv2.rotate(image, cv2.ROTATE_90_CLOCKWISE)
        else:
            raise ScriptError(f'Invalid device orientation: {self.orientation}')

        return image

    @cached_property
    def screenshot_deque(self):
        try:
            length = int(self.config.Error_ScreenshotLength)
        except ValueError:
            logger.error(f'Error_ScreenshotLength={self.config.Error_ScreenshotLength} is not an integer')
            raise RequestHumanTakeover
        # Limit in 1~300
        length = max(1, min(length, 300))
        return deque(maxlen=length)

    def save_screenshot(self, genre='items', interval=None, to_base_folder=False):
        """Save a screenshot. Use millisecond timestamp as file name.

        Args:
            genre (str, optional): Screenshot type.
            interval (int, float): Seconds between two save. Saves in the interval will be dropped.
            to_base_folder (bool): If save to base folder.

        Returns:
            bool: True if save succeed.
        """
        now = time.time()
        if interval is None:
            interval = self.config.SCREEN_SHOT_SAVE_INTERVAL

        if now - self._last_save_time.get(genre, 0) > interval:
            fmt = 'png'
            file = '%s.%s' % (int(now * 1000), fmt)

            folder = self.config.SCREEN_SHOT_SAVE_FOLDER_BASE if to_base_folder else self.config.SCREEN_SHOT_SAVE_FOLDER
            folder = os.path.join(folder, genre)
            if not os.path.exists(folder):
                os.mkdir(folder)

            file = os.path.join(folder, file)
            self.image_save(file)
            self._last_save_time[genre] = now
            return True
        else:
            self._last_save_time[genre] = now
            return False

    def screenshot_last_save_time_reset(self, genre):
        self._last_save_time[genre] = 0

    def screenshot_interval_set(self, interval=None):
        """
        Args:
            interval (int, float, str):
                Minimum interval between 2 screenshots in seconds.
                Or None for Optimization_ScreenshotInterval, 'combat' for Optimization_CombatScreenshotInterval
        """
        if interval is None:
            origin = self.config.Optimization_ScreenshotInterval
            interval = limit_in(origin, 0.1, 0.3)
            if interval != origin:
                logger.warning(f'Optimization.ScreenshotInterval {origin} is revised to {interval}')
                self.config.Optimization_ScreenshotInterval = interval
            # Allow nemu_ipc to have a lower default
            if self.config.Emulator_ScreenshotMethod in ['nemu_ipc', 'ldopengl']:
                interval = limit_in(origin, 0.1, 0.2)
        elif interval == 'combat':
            origin = self.config.Optimization_CombatScreenshotInterval
            interval = limit_in(origin, 0.3, 1.0)
            if interval != origin:
                logger.warning(f'Optimization.CombatScreenshotInterval {origin} is revised to {interval}')
                self.config.Optimization_CombatScreenshotInterval = interval
        elif isinstance(interval, (int, float)):
            # No limitation for manual set in code
            pass
        else:
            logger.warning(f'Unknown screenshot interval: {interval}')
            raise ScriptError(f'Unknown screenshot interval: {interval}')
        # Screenshot interval in scrcpy is meaningless,
        # video stream is received continuously no matter you use it or not.
        if self.config.Emulator_ScreenshotMethod == 'scrcpy':
            interval = 0.1

        if interval != self._screenshot_interval.limit:
            logger.info(f'Screenshot interval set to {interval}s')
            self._screenshot_interval.limit = interval
        self.error_tracker.on_interval_set(interval)

    def image_show(self, image=None):
        if image is None:
            image = self.image
        Image.fromarray(image).show()

    def image_save(self, file=None):
        if file is None:
            file = f'{int(time.time() * 1000)}.png'
        save_image(self.image, file)

    def check_screen_size(self):
        """
        Every frame is normalized to the 1280x720 working space by
        normalize_screen() (16:9 downscale, letterbox crop, or stretch), so
        this check passes for any resolution. Take a screenshot before call.
        """
        if self._screen_size_checked:
            return True

        orientated = False
        for _ in range(2):
            # Check screen size
            width, height = image_size(self.image)
            logger.attr('Screen_size', f'{width}x{height}')
            if width == 1280 and height == 720:
                self._screen_size_checked = True
                return True
            elif not orientated and (width == 720 and height == 1280):
                logger.info('Received orientated screenshot, handling')
                self.get_orientation()
                self.image = self._handle_orientated_image(self.image)
                orientated = True
                width, height = image_size(self.image)
                if width == 720 and height == 1280:
                    logger.info('Unable to handle orientated screenshot, continue for now')
                    return True
                else:
                    continue
            elif self.config.Emulator_Serial == 'wsa-0':
                self.display_resize_wsa(0)
                return False
            elif hasattr(self, 'app_is_running') and not self.app_is_running():
                logger.warning('Received orientated screenshot, game not running')
                return True
            else:
                logger.critical(f'Resolution not supported: {width}x{height}')
                logger.critical('Please set emulator resolution to 1280x720 or a 16:9 resolution >= 1280x720')
                raise RequestHumanTakeover

    def check_screen_black(self):
        if self._screen_black_checked:
            return True
        # Check screen color
        # May get a pure black screenshot on some emulators.
        color = get_color(self.image, area=(0, 0, 1280, 720))
        if sum(color) < 1:
            if self.config.Emulator_Serial == 'wsa-0':
                for _ in range(2):
                    display = self.get_display_id()
                    if display == 0:
                        return True
                logger.info(f'Game running on display {display}')
                logger.warning('Game not running on display 0, will be restarted')
                self.app_stop_uiautomator2()
                return False
            elif self.config.Emulator_ScreenshotMethod == 'uiautomator2':
                logger.warning(f'Received pure black screenshots from emulator, color: {color}')
                logger.warning('Uninstall minicap and retry')
                self.uninstall_minicap()
                self._screen_black_checked = False
                return False
            else:
                logger.warning(f'Received pure black screenshots from emulator, color: {color}')
                logger.warning(f'Screenshot method `{self.config.Emulator_ScreenshotMethod}` '
                               f'may not work on emulator `{self.serial}`, or the emulator is not fully started')
                if self.is_mumu_family:
                    if self.config.Emulator_ScreenshotMethod == 'DroidCast':
                        self.droidcast_stop()
                    else:
                        logger.warning('If you are using MuMu X, please upgrade to version >= 12.1.5.0')
                self._screen_black_checked = False
                return False
        else:
            self._screen_black_checked = True
            return True
