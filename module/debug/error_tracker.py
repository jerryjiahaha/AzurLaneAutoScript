"""Probabilistic error-state tracker.

Signals that raise the error probability:
- identical consecutive screenshots (the game screen is not changing), scaled
  as p = 1 - STREAK_DECAY ** streak,
- repeated clicks on the same button (GameTooManyClick precursor),
- the built-in stuck timer reaching its limit (the error is then confirmed).

Behavior:
- p >= THRESHOLD_STAGE: a candidate error-case directory is staged under
  log/error_candidate/<ts>/ and every screenshot is archived into it while the
  screenshot cadence is escalated (down to 0.2s), so the seconds before a
  freeze are captured densely.
- p drops below THRESHOLD_CLEAR (the screen changed again, e.g. only a slow
  transition): the candidate directory is deleted and the probability resets.
- On a confirmed error the error handler moves the staged frames into the
  formal log/error/<case>/ directory via finalize().
"""

import os
import shutil
import time

import cv2

from module.base.utils import save_image
from module.debug import settings
from module.logger import logger

FRAME_HASH_SIZE = (32, 18)


def _frame_hash(image):
    """Cheap perceptual signature of a working-space frame (32x18 RGB bytes)."""
    small = cv2.resize(image, FRAME_HASH_SIZE, interpolation=cv2.INTER_AREA)
    return small.tobytes()


def _frames_same(hash_a, hash_b, max_diff=256):
    """Near-identity check for frame hashes. The game keeps subtle animations
    running on "stuck" screens (sparkles, counters), which change a handful of
    hash bytes; a real screen change flips nearly every byte."""
    return sum(a != b for a, b in zip(hash_a, hash_b)) <= max_diff


class CandidateCase:
    """A staged candidate error case: a directory collecting screenshots at
    escalating cadence while the error probability is high."""

    def __init__(self, root=settings.CANDIDATE_ROOT):
        self.timestamp = int(time.time() * 1000)
        self.path = os.path.join(root, str(self.timestamp))
        os.makedirs(self.path, exist_ok=True)
        self.frame_count = 0
        logger.info(f'[Debug] Staging candidate error case: {self.path}')

    def add_frame(self, image):
        self.frame_count += 1
        save_image(image, os.path.join(self.path, f'cand_{self.frame_count:04d}.png'))

    def release(self):
        """Delete the candidate directory after a false alarm."""
        if os.path.isdir(self.path):
            shutil.rmtree(self.path, ignore_errors=True)
        logger.info(f'[Debug] False alarm, removed candidate error case: {self.path}')

    def move_into(self, case_dir):
        """Move staged frames into a formal case directory.

        Returns:
            int: Number of frames moved.
        """
        if not os.path.isdir(self.path):
            return 0
        moved = 0
        for name in sorted(os.listdir(self.path)):
            if name.endswith('.png'):
                dst = os.path.join(case_dir, f'progressive_{moved:04d}.png')
                shutil.move(os.path.join(self.path, name), dst)
                moved += 1
        try:
            os.rmdir(self.path)
        except OSError:
            pass
        return moved


class ErrorTracker:
    """State machine turning weak error signals into a staged, escalating
    capture of the seconds before a freeze."""

    def __init__(self):
        self.enabled = settings.DEBUG_ENABLED
        self.probability = 0.0
        self.streak = 0
        self.candidate = None
        self._last_hash = None
        self._last_button = None
        self._click_count = 0
        self._same_since = None
        self._last_activity = None
        self._flow_limit = 0.3

    # ------------------------------------------------------------------ signals

    def on_screenshot(self, image, device=None):
        """Feed one working-space screenshot. `device` is optional (used to
        escalate the screenshot cadence); unit tests may pass a stub or None."""
        if not self.enabled or image is None:
            return
        frame_hash = _frame_hash(image)
        now = time.time()
        if self._last_hash is not None and _frames_same(frame_hash, self._last_hash):
            if self._same_since is None:
                self._same_since = now
            t_same = now - self._same_since
            self.probability = max(
                self.probability, 1 - settings.STREAK_DECAY ** (t_same / settings.TIME_UNIT))
        else:
            self._same_since = None
            self.probability *= 0.25
        self._last_hash = frame_hash
        self._manage(device)
        self._apply_cadence(device)
        if self.candidate is not None:
            self.candidate.add_frame(image)

    def on_click(self, button):
        """Feed a click on `button`; repeated identical clicks raise the
        probability (GameTooManyClick precursor)."""
        if not self.enabled:
            return
        name = str(button)
        self._last_activity = time.time()
        if name == self._last_button:
            self._click_count += 1
        else:
            self._last_button = name
            self._click_count = 1
        if self._click_count >= settings.CLICK_REPEAT_LIMIT:
            self.probability = max(self.probability, settings.CLICK_REPEAT_P)

    def on_stuck_reached(self):
        """The built-in stuck timer fired: the error is effectively confirmed."""
        if not self.enabled:
            return
        self.probability = 1.0

    def on_interval_set(self, limit):
        """The flow explicitly set the screenshot interval (e.g. combat 1.0s).
        The tracker never slows below a deliberately slow flow interval."""
        self._flow_limit = float(limit)

    def reset(self, device=None):
        """Full reset: drop any candidate dir and restore the screenshot
        cadence. Used by unit tests and after a false alarm."""
        self.probability = 0.0
        self._last_hash = None
        self._same_since = None
        self._click_count = 0
        self._last_activity = None
        self._flow_limit = 0.3
        if self.candidate is not None:
            self.candidate.release()
            self.candidate = None
        self._apply_cadence(device)

    # ------------------------------------------------------------ case staging

    def _manage(self, device=None):
        p = self.probability
        static_since = self._same_since
        static_time = (time.time() - static_since) if static_since is not None else 0.0
        if (p >= settings.THRESHOLD_STAGE
                and static_time >= settings.MIN_STAGE_TIME
                and self.candidate is None):
            self.candidate = CandidateCase()
        elif self.candidate is not None and p < settings.THRESHOLD_CLEAR:
            self.candidate.release()
            self.candidate = None

    def _target_interval(self):
        """Adaptive cadence target (seconds between screenshots).

        Fast while the screen is changing or the flow is interacting; decays to
        a heartbeat while the screen stays static; a fast capture window while
        a stuck is forming (probability high, freeze fresh). Never slower than
        a deliberately slow flow interval (e.g. combat 1.0s)."""
        now = time.time()
        t_same = (now - self._same_since) if self._same_since is not None else 0.0
        if self._last_activity is not None and (now - self._last_activity) <= settings.ACTIVITY_WINDOW:
            interval = settings.FAST_INTERVAL
        elif t_same < 1.0:
            interval = settings.FAST_INTERVAL
        elif t_same < settings.STATIC_MID_TIME:
            interval = settings.STATIC_MID_INTERVAL
        elif t_same < settings.STATIC_SLOW_TIME:
            interval = settings.STATIC_SLOW_INTERVAL
        else:
            interval = settings.HEARTBEAT_INTERVAL
        # Freeze-onset window: probability staged and the freeze is still fresh,
        # capture at max cadence; the evidence decays to a heartbeat afterwards.
        if self.probability >= settings.THRESHOLD_STAGE and t_same < settings.STATIC_MID_TIME:
            interval = min(interval, settings.FAST_INTERVAL)
        cap = self._flow_limit if self._flow_limit > 0.3 else settings.HEARTBEAT_INTERVAL
        return min(interval, cap)

    def _apply_cadence(self, device=None):
        if device is None:
            return
        timer = getattr(device, '_screenshot_interval', None)
        if timer is None:
            return
        target = self._target_interval()
        if timer.limit != target:
            timer.limit = target

    # ---------------------------------------------------------------- finalize

    def finalize(self, case_dir):
        """Called by the error handler on a confirmed error: move staged frames
        into the formal case directory.

        Returns:
            int: Number of staged frames moved.
        """
        if not self.enabled or self.candidate is None:
            return 0
        moved = self.candidate.move_into(case_dir)
        self.candidate = None
        if moved:
            logger.info(f'[Debug] {moved} staged frames moved into {case_dir}')
        return moved
