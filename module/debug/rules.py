"""Rule-based auto-fix for confirmed error cases.

Two rules:
- extract_template: a check button in the error's waiting set matches the frozen
  frame at 0.5..0.85 (template drift). Cut the button region from the frozen
  frame, verify it is specific to this screen (does not also match the
  pre-freeze frames), then either draft it into the case dir or, when
  ALAS_DEBUG_AUTOFIX is enabled, overwrite the server asset (the same operation
  as manually re-extracting an asset from actual rendering).
- click_confirm: a themed blue confirm popup (確定/OK) is detected on the frozen
  frame. Best-effort live click, only when ALAS_DEBUG_AUTOFIX_CLICK is enabled.
"""

import os

import cv2
import numpy as np

from module.base.utils import crop, rgb2luma, save_image
from module.debug import settings
from module.handler.sensitive_info import handle_sensitive_image
from module.logger import logger

SPECIFICITY_THRESHOLD = 0.85


def _button_by_name(name):
    from module.ui.page import Page
    for page in Page.iter_pages():
        button = page.check_button
        if button is not None and str(button) == name:
            return button
    return None


def decide(findings, frames):
    """Turn analysis findings into fix actions (not yet applied)."""
    actions = []
    drifts = [item for item in findings.get('page_checks', [])
              if item.get('flag') == 'drift' and item.get('in_waiting_set')]
    if len(drifts) > 1:
        # Ambiguity guard: a frame matching several page checks at 0.5-0.85 is
        # not identifiable as any single page (live case 1786209400778 matched
        # 5 checks on a non-dorm frame). Extracting templates for all of them
        # would corrupt every affected page detection, so extract none.
        names = ', '.join(item['name'] for item in drifts)
        for item in drifts:
            actions.append({
                'type': 'extract_template',
                'button': item['name'],
                'page': item.get('page', ''),
                'area': list(item.get('area', ())),
                'old_sim': item['sim'],
                'status': f'skipped: ambiguous frame ({len(drifts)} drift candidates: {names})',
            })
    elif drifts:
        item = drifts[0]
        actions.append({
            'type': 'extract_template',
            'button': item['name'],
            'page': item.get('page', ''),
            'area': list(item.get('area', ())),
            'old_sim': item['sim'],
        })
    popup = findings.get('confirm_popup', {})
    if popup.get('found'):
        actions.append({
            'type': 'click_confirm',
            'text': popup.get('text', ''),
            'point': popup.get('click_point'),
        })
    return actions


def _apply_extract_template(action, case_dir, frames):
    from module.debug.error_tracker import _frame_hash, _frames_same
    button = _button_by_name(action['button'])
    if button is None:
        return 'skipped: button not resolved'
    if not frames:
        return 'skipped: no frames'
    final = frames[-1][1]
    last_hash = _frame_hash(final)

    # Specificity gate: the candidate must not also match the pre-freeze frames.
    offset = np.array((-3, -3, 3, 3))
    candidate = rgb2luma(crop(final, button.area, copy=False))
    for name, image in frames[:-1]:
        if _frames_same(_frame_hash(image), last_hash):
            continue  # same frozen screen
        region = rgb2luma(crop(image, offset + button.area, copy=False))
        res = cv2.matchTemplate(candidate, region, cv2.TM_CCOEFF_NORMED)
        _, sim, _, _ = cv2.minMaxLoc(res)
        if sim >= SPECIFICITY_THRESHOLD:
            return f'skipped: candidate also matches pre-freeze frame {name} ({sim:.2f})'

    full_frame = handle_sensitive_image(final.copy())
    suggested_dir = os.path.join(case_dir, 'suggested_assets')
    os.makedirs(suggested_dir, exist_ok=True)
    suggestion_path = os.path.join(suggested_dir, f'{action["button"]}.png')
    # Full 720p frame: load_image(file, area) crops the button area from it.
    save_image(full_frame, suggestion_path)

    if settings.AUTOFIX_TEMPLATE:
        asset = button.file
        save_image(full_frame, asset)
        logger.info(f'[Debug] Auto-fix: refreshed asset {asset} '
                    f'(old similarity {action["old_sim"]})')
        return f'applied: overwrote {asset} (old sim {action["old_sim"]})'
    return f'drafted: {suggestion_path} (autofix disabled)'


def _apply_click_confirm(action, device):
    if device is None or not settings.AUTOFIX_CLICK:
        return 'skipped: live click disabled'
    from module.base.button import Button
    point = action['point']
    button = Button(area=(), color=(),
                    button=(point[0] - 8, point[1] - 8, point[0] + 8, point[1] + 8),
                    name='DEBUG_CONFIRM_CLICK')
    device.click(button)
    logger.info(f'[Debug] Auto-fix: clicked confirm popup at {point} '
                f'(text "{action["text"]}")')
    return f'applied: clicked {point} ({action["text"]})'


def apply(actions, case_dir, frames, device=None):
    """Apply fix actions, recording their outcome on each action dict."""
    for action in actions:
        if 'status' in action:
            continue  # pre-decided (e.g. ambiguity guard)
        try:
            if action['type'] == 'extract_template':
                action['status'] = _apply_extract_template(action, case_dir, frames)
            elif action['type'] == 'click_confirm':
                action['status'] = _apply_click_confirm(action, device)
            else:
                action['status'] = f'skipped: unknown rule {action["type"]}'
        except Exception as e:
            action['status'] = f'failed: {e}'
            logger.warning(f'[Debug] Auto-fix rule {action["type"]} failed: {e}')
    return actions
