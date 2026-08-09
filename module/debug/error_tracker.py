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
        if not os.path.isdir(self.path):
            # The dir may have been cleaned externally while the case is
            # staged; recreate it so the capture never crashes error handling.
            os.makedirs(self.path, exist_ok=True)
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


class TaskSession:
    """Action-anchored capture archive for one task round.

    Every action archives the frame before it (pre), then the following
    screenshots as post/burst/trail frames (deduplicated). The whole directory
    is purged when the task round succeeds, or moved into the formal error case
    when it fails, giving the error record the full state-check history.
    """

    def __init__(self, name, root=settings.SESSION_ROOT):
        self.path = os.path.join(root, f'{name}_{int(time.time() * 1000)}')
        os.makedirs(self.path, exist_ok=True)
        self.sequence = 0
        self._last_hash = None
        logger.info(f'[Debug] Session archive started: {self.path}')

    def _save(self, image, filename):
        if not os.path.isdir(self.path):
            # The dir may have been cleaned externally while the session is
            # active; recreate it so the capture never crashes the task.
            os.makedirs(self.path, exist_ok=True)
        ok, buf = cv2.imencode(
            '.jpg', cv2.cvtColor(image, cv2.COLOR_RGB2BGR),
            [int(cv2.IMWRITE_JPEG_QUALITY), settings.SESSION_JPEG_QUALITY])
        if ok:
            with open(os.path.join(self.path, filename), 'wb') as f:
                f.write(buf.tobytes())

    def begin_action(self, image):
        self.sequence += 1
        self._last_hash = None
        self._save(image, f's{self.sequence:03d}_pre.jpg')
        return self.sequence

    def add_frame(self, image, role, index):
        frame_hash = _frame_hash(image)
        if self._last_hash is not None and _frames_same(frame_hash, self._last_hash):
            return False  # dedup: an unchanged screen adds no evidence
        self._last_hash = frame_hash
        self._save(image, f's{self.sequence:03d}_{role}{index}.jpg')
        return True

    def purge(self):
        if os.path.isdir(self.path):
            shutil.rmtree(self.path, ignore_errors=True)
        logger.info(f'[Debug] Task succeeded, purged session archive: {self.path}')

    def move_into(self, case_dir):
        if not os.path.isdir(self.path):
            return 0
        dst = os.path.join(case_dir, 'session_archive')
        shutil.move(self.path, dst)
        logger.info(f'[Debug] Session archive moved into {dst}')
        return 1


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
        self._last_action = None
        self._flow_limit = 0.3
        self.session = None
        self._post_pending = False
        self._burst_index = 0
        self._trail_index = 0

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
        self._session_add_frame(image)

    def on_click(self, button, image=None):
        """Feed a click on `button`; repeated identical clicks raise the
        probability (GameTooManyClick precursor). Also starts the action-anchored
        capture sequence (pre/burst/trail) for the task-round session."""
        if not self.enabled:
            return
        name = str(button)
        self._last_activity = time.time()
        self.on_action(name, image)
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

    # ------------------------------------------------------- task-round session

    def start_session(self, name):
        """Start a task-round capture session (action-anchored state checks)."""
        if not self.enabled or not settings.SESSION_ENABLED:
            return
        self.end_session(success=True)  # close any stale session
        self._purge_stale_sessions()
        self.session = TaskSession(name)

    def end_session(self, success=True, case_dir=None):
        """Close the task-round session: purge on success; on failure keep the
        archive on disk (finalize() promotes it into the error case)."""
        if self.session is None:
            return
        if success:
            self.session.purge()
            self.session = None
        elif case_dir is not None:
            self.session.move_into(case_dir)
            self.session = None
        self._post_pending = False
        self._burst_index = 0
        self._trail_index = 0

    def _purge_stale_sessions(self, max_age=3600):
        """Drop leftover session dirs from rounds that never got promoted."""
        root = settings.SESSION_ROOT
        if not os.path.isdir(root):
            return
        now = time.time()
        for name in os.listdir(root):
            path = os.path.join(root, name)
            try:
                if now - os.path.getmtime(path) > max_age:
                    shutil.rmtree(path, ignore_errors=True)
            except OSError:
                pass

    def on_action(self, name='', image=None):
        """An action (click/swipe/drag) is about to happen: archive the current
        frame as the pre-action evidence and start the burst/trail sequence."""
        if not self.enabled:
            return
        self._last_action = time.time()
        if self.session is not None:
            if image is None:
                image = getattr(self, 'device_image', None)
            if image is not None:
                self.session.begin_action(image)
            self._post_pending = True
            self._burst_index = 0
            self._trail_index = 0

    def _session_add_frame(self, image):
        if self.session is None or self._last_action is None:
            return
        now = time.time()
        since_action = now - self._last_action
        if self._post_pending:
            self._post_pending = False
            self.session.add_frame(image, 'post', 0)
        elif since_action < settings.BURST_TIME:
            self._burst_index += 1
            self.session.add_frame(image, 'b', self._burst_index)
        elif since_action < settings.BURST_TIME + settings.TRAIL_TIME:
            self._trail_index += 1
            self.session.add_frame(image, 't', self._trail_index)
        # beyond the trail window: the next action starts a new sequence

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
        if self.session is not None:
            self.session.purge()
            self.session = None
        self._post_pending = False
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
        since_action = (now - self._last_action) if self._last_action is not None else None
        if since_action is not None and since_action < settings.BURST_TIME:
            interval = settings.BURST_INTERVAL
        elif since_action is not None and since_action < settings.BURST_TIME + settings.TRAIL_TIME:
            interval = settings.TRAIL_INTERVAL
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
        if not self.enabled:
            return 0
        moved = 0
        if self.candidate is not None:
            moved += self.candidate.move_into(case_dir)
            self.candidate = None
        if self.session is not None:
            moved += self.session.move_into(case_dir)
            self.session = None
        if moved:
            logger.info(f'[Debug] {moved} staged elements moved into {case_dir}')
        return moved
