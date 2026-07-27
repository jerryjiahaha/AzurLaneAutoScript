from __future__ import annotations
import cv2
import numpy as np
from dataclasses import dataclass
from pathlib import Path

# ---------------------------------------------------------------------------
# Asset: single-channel BGR template crop for 完成 button (JP 1280x720)
# ---------------------------------------------------------------------------
_WANCHENG_BUTTON_CROP: np.ndarray | None = None
_WANCHENG_BUTTON_PATH = None


def _load_wancheng_template():
    """Lazy-load the 完成 button template from the project's asset file.
    Must be called after `set_server('jp')` if using the project's asset
    infrastructure, or after calling `init_wancheng_template(path)` with a
    direct path to REWARD_1.png."""
    global _WANCHENG_BUTTON_CROP, _WANCHENG_BUTTON_PATH
    if _WANCHENG_BUTTON_CROP is not None:
        return
    if _WANCHENG_BUTTON_PATH is None:
        # Default: load from project asset via Button infrastructure
        import sys
        _ROOT = Path(__file__).resolve().parents[1]
        if str(_ROOT) not in sys.path:
            sys.path.insert(0, str(_ROOT))
        from module.config.server import set_server
        from module.commission.assets import REWARD_1
        set_server('jp')
        ref = cv2.imread(REWARD_1.file)
        area = REWARD_1.area  # (432, 273, 476, 294) for JP
    else:
        ref = cv2.imread(str(_WANCHENG_BUTTON_PATH))
        area = (432, 273, 476, 294)
    _WANCHENG_BUTTON_CROP = ref[area[1]:area[3], area[0]:area[2]]


def init_wancheng_template(path: str | Path):
    """Point to REWARD_1 asset PNG for headless (no module.*) simulation."""
    global _WANCHENG_BUTTON_PATH, _WANCHENG_BUTTON_CROP
    _WANCHENG_BUTTON_PATH = Path(path)
    _WANCHENG_BUTTON_CROP = None
    _load_wancheng_template()


# ---------------------------------------------------------------------------
# Result types
# ---------------------------------------------------------------------------
@dataclass
class CompletionJudgment:
    """Result of analyzing a commission completion popup."""
    state: str
    """'normal' | 'oil_capped' | 'no_wancheng'"""

    wancheng_score: float = 0.0
    """Template-match score for 完成 button on the before image."""

    wancheng_position: tuple[int, int] | None = None
    """(x, y) of the 完成 button in before image."""

    after_wancheng_score: float = 0.0
    """Template-match score for 完成 button on the after image."""

    pixel_diff_pct: float = 0.0
    """Percentage of pixels that changed (diff > 30) between before and after."""

    diagnosis: str = ''
    """Human-readable summary."""


def template_match(image: np.ndarray, template: np.ndarray, threshold: float = 0.75) -> tuple[float, tuple[int, int] | None]:
    """Template-match a BGR template against a BGR image. Returns (score, (x, y)) or (0.0, None)."""
    if template.size == 0:
        return 0.0, None
    gray_img = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    gray_tpl = cv2.cvtColor(template, cv2.COLOR_BGR2GRAY)
    result = cv2.matchTemplate(gray_img, gray_tpl, cv2.TM_CCOEFF_NORMED)
    _, max_val, _, max_loc = cv2.minMaxLoc(result)
    if max_val >= threshold:
        return float(max_val), (int(max_loc[0]), int(max_loc[1]))
    return 0.0, None


def pixel_diff_pct(before: np.ndarray, after: np.ndarray, threshold: int = 30) -> float:
    """Return percentage of pixels where absdiff > threshold."""
    diff = cv2.absdiff(before, after)
    diff_gray = cv2.cvtColor(diff, cv2.COLOR_BGR2GRAY)
    changed = int((diff_gray > threshold).sum())
    total = diff_gray.size
    return 100.0 * changed / total


def judge_completion(before_img: np.ndarray, after_img: np.ndarray) -> CompletionJudgment:
    """Analyze a commission completion popup by comparing before/after click screenshots.

    Args:
        before_img: Screenshot showing the 完成 button (BGR numpy array).
        after_img: Screenshot taken ~500ms after clicking 完成.

    Returns:
        CompletionJudgment with state and diagnostics.
    """
    _load_wancheng_template()
    if _WANCHENG_BUTTON_CROP is None:
        return CompletionJudgment(
            state='no_wancheng',
            diagnosis='Template not loaded. Call init_wancheng_template() or import module.commission.assets.'
        )

    # 1) Detect 完成 button in before image
    score, pos = template_match(before_img, _WANCHENG_BUTTON_CROP, threshold=0.75)
    if pos is None:
        return CompletionJudgment(
            state='no_wancheng',
            wancheng_score=score,
            diagnosis='完成 button not found in before image. Not on commission completion popup.'
        )

    # 2) Detect 完成 button in after image
    after_score, after_pos = template_match(after_img, _WANCHENG_BUTTON_CROP, threshold=0.75)

    # 3) Compute pixel diff
    diff_pct = pixel_diff_pct(before_img, after_img, threshold=30)

    # 4) Classify
    button_persists = after_pos is not None and after_score > 0.75
    if button_persists:
        # Check if position is substantially the same
        dx = abs(after_pos[0] - pos[0]) if after_pos else 999
        dy = abs(after_pos[1] - pos[1]) if after_pos else 999
        same_pos = dx < 20 and dy < 20
        if same_pos and diff_pct < 15.0:
            return CompletionJudgment(
                state='oil_capped',
                wancheng_score=score,
                wancheng_position=pos,
                after_wancheng_score=after_score,
                pixel_diff_pct=diff_pct,
                diagnosis=f'Oil capped: button persists at same position (score={after_score:.4f}), diff={diff_pct:.1f}%.'
            )

    # Normal transition
    return CompletionJudgment(
        state='normal',
        wancheng_score=score,
        wancheng_position=pos,
        after_wancheng_score=after_score,
        pixel_diff_pct=diff_pct,
        diagnosis=f'Normal completion: button score dropped from {score:.4f} to {after_score:.4f}, diff={diff_pct:.1f}%.'
    )
