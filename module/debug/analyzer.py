"""Deterministic analysis of a finalized error case directory.

Probes (all run on the 720p working-space frames saved with the case):
- timeline: which frames are identical, i.e. when the screen froze;
- page-check template drift: luma match of every registered page check button
  on the frozen frame, flagged when similarity sits in the 0.5..0.85 band
  (below the 0.85 appear threshold but clearly not a miss);
- themed confirm popup: blue confirm button (HSV) with a white OCR label;
- coarse screen text: OCR of the bright text lines, to help identify the page.

Writes analysis.json (machine readable) and analysis.md (human readable) into
the case directory. Never raises: the caller is inside error handling.
"""

import json
import os
import re

import cv2
import numpy as np

import module.config.server as server
from module.base.utils import crop, rgb2luma
from module.logger import logger

POPUP_BAND = (330, 460, 960, 560)  # 720p, mirrors POPUP_CONFIRM_OCR_AREA
POPUP_TEXT = ('定', '確定', '确认', '确定', 'OK', 'CONFIRM', 'YES')

# Similarity band that suggests a drifting template: above a clear miss, below
# the 0.85 appear threshold.
DRIFT_MIN = 0.5
DRIFT_MAX = 0.85


def _read_case_frames(case_dir):
    frames = []
    for name in sorted(os.listdir(case_dir)):
        if not name.endswith('.png'):
            continue
        path = os.path.join(case_dir, name)
        image = cv2.imread(path)
        if image is None:
            continue
        image = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        frames.append((name, image))
    return frames


def parse_error(log_text):
    """Extract error type, message, waiting set and flow from a case log.txt."""
    error = {'type': None, 'message': '', 'flow': None, 'waiting_set': []}
    lines = log_text.splitlines()
    for index, line in enumerate(lines):
        if 'ERROR' in line:
            # ALAS errors are logged as <ClassName>: <message>; class names end in
            # Error, Timeout, or Exception (e.g. AdbTimeout, RuntimeError).
            m = re.search(r'(\w+(?:Error|Timeout|Exception)):?\s*(.*)', line)
            if m:
                error['type'] = m.group(1)
                error['message'] = m.group(2).strip()
        if error['waiting_set'] == [] and 'Waiting for' in line:
            # The set literal wraps across lines in the log
            m = re.search(r'Waiting for (\{.*?\})', log_text, re.DOTALL)
            if m:
                try:
                    error['waiting_set'] = sorted(eval(m.group(1)))
                except Exception:
                    error['waiting_set'] = []
    # The task banner: the header block's uppercase title (the ═ decorations
    # are stripped when the error log excerpt is saved)
    for index, line in enumerate(lines[:12]):
        text = line.strip()
        if text.isupper() and text.replace('_', '').isalpha() and 3 <= len(text) <= 40:
            error['flow'] = text
            break
    return error


def frame_timeline(frames):
    """Find when the screen froze: the longest run of frames identical to the
    last frame."""
    from module.debug.error_tracker import _frame_hash, _frames_same
    if len(frames) < 2:
        return {'frozen': False, 'frozen_at': None, 'identical_count': 0}
    hashes = []
    for _, image in frames:
        hashes.append(_frame_hash(image))
    last = hashes[-1]
    frozen_at = None
    for i in range(len(hashes) - 2, -1, -1):
        if _frames_same(hashes[i], last):
            frozen_at = i
        else:
            break
    return {
        'frozen': frozen_at is not None,
        'frozen_at': frames[frozen_at][0] if frozen_at is not None else None,
        'identical_count': len(hashes) - frozen_at if frozen_at is not None else 0,
    }


def _template_sim(button, image):
    try:
        button.ensure_template()
        button.ensure_luma_template()
        offset = np.array((-3, -3, 3, 3))
        region = rgb2luma(crop(image, offset + button.area, copy=False))
        res = cv2.matchTemplate(button.image_luma, region, cv2.TM_CCOEFF_NORMED)
        _, sim, _, _ = cv2.minMaxLoc(res)
        return round(float(sim), 3)
    except Exception:
        return None


def probe_page_checks(final_frame, waiting_set):
    """Luma-match every registered page check button on the frozen frame."""
    from module.ui.page import Page

    results = []
    for page in Page.iter_pages():
        button = page.check_button
        if button is None:
            continue
        sim = _template_sim(button, final_frame)
        if sim is None:
            continue
        flag = 'match' if sim >= 0.85 else ('drift' if sim >= DRIFT_MIN else 'miss')
        results.append({
            'name': str(button),
            'page': str(page),
            'area': button.area,
            'sim': sim,
            'flag': flag,
            'in_waiting_set': str(button) in waiting_set,
        })
    return results


def probe_confirm_popup(final_frame):
    """Detect a themed blue confirm button with a white OCR label (the gacha
    popup class of failures). Mirrors handle_popup_confirm_ocr's detection."""
    from module.base.utils import ocr_text_lines
    from module.ocr.models import OCR_MODEL

    image = crop(final_frame, POPUP_BAND)
    hsv = cv2.cvtColor(image, cv2.COLOR_RGB2HSV)
    blue = (hsv[:, :, 0] > 95) & (hsv[:, :, 0] < 130) \
        & (hsv[:, :, 1] > 80) & (hsv[:, :, 2] > 110)
    if not blue.any():
        return {'found': False, 'text': '', 'click_point': None}
    bys, bxs = np.where(blue)
    button_image = image[bys.min():bys.max() + 1, bxs.min():bxs.max() + 1]
    mask = button_image.min(axis=2) > 150
    if mask.sum() < 20:
        return {'found': False, 'text': '', 'click_point': None}
    lines = ocr_text_lines(mask)
    if not lines:
        return {'found': False, 'text': '', 'click_point': None}
    try:
        model = OCR_MODEL.cnocr
    except Exception:
        return {'found': False, 'text': '', 'click_point': None}
    for x1, y1, x2, y2 in lines:
        if (x2 - x1 + 1) * 32 < 8 * (y2 - y1 + 1):
            continue
        line_image = np.zeros((y2 - y1 + 1, x2 - x1 + 1), dtype=np.uint8)
        line_image[mask[y1:y2 + 1, x1:x2 + 1]] = 255
        try:
            text = model.ocr_for_single_line(line_image)
        except Exception:
            continue
        if not text:
            continue
        text_str = ''.join(text).replace(' ', '').upper()
        if any(target in text_str for target in POPUP_TEXT):
            click = (
                int(POPUP_BAND[0] + bxs.min() + (x1 + x2) // 2),
                int(POPUP_BAND[1] + bys.min() + (y1 + y2) // 2),
            )
            return {'found': True, 'text': text_str, 'click_point': click}
    return {'found': False, 'text': '', 'click_point': None}


def probe_screen_text(final_frame, max_lines=10):
    """OCR the bright text lines of the frozen frame to identify the page."""
    from module.base.utils import ocr_text_lines
    from module.ocr.models import OCR_MODEL

    mask = final_frame.min(axis=2) > 150
    lines = ocr_text_lines(mask)
    if len(lines) > 40 or not lines:
        return []
    try:
        model = OCR_MODEL.cnocr
    except Exception:
        return []
    results = []
    for x1, y1, x2, y2 in lines:
        if (x2 - x1 + 1) * 32 < 8 * (y2 - y1 + 1):
            continue
        line_image = np.zeros((y2 - y1 + 1, x2 - x1 + 1), dtype=np.uint8)
        line_image[mask[y1:y2 + 1, x1:x2 + 1]] = 255
        try:
            text = ''.join(model.ocr_for_single_line(line_image))
        except Exception:
            continue
        if text:
            results.append({'text': text, 'box': (x1, y1, x2, y2)})
        if len(results) >= max_lines:
            break
    return results


def write_report(case_dir, findings):
    with open(os.path.join(case_dir, 'analysis.json'), 'w', encoding='utf-8') as f:
        json.dump(findings, f, ensure_ascii=False, indent=2)

    lines = [
        '# Error case analysis',
        '',
        f"- case: {os.path.basename(case_dir)}",
        f"- error: {findings['error']['type']} {findings['error']['message']}",
        f"- flow: {findings['error']['flow']}",
        f"- server: {server.server}",
        f"- frames: {findings['frames']['count']} (progressive {findings['frames'].get('progressive', 0)})",
        f"- frozen: {findings['frames'].get('frozen_at')} ({findings['frames'].get('identical_count')} identical)",
        '',
        '## Waiting set',
        '',
    ]
    if findings['error']['waiting_set']:
        lines.append('```')
        lines.extend(findings['error']['waiting_set'])
        lines.append('```')
    else:
        lines.append('(none parsed)')
    lines += ['', '## Page-check similarity (frozen frame)', '']
    for item in findings['page_checks']:
        mark = {'match': 'OK', 'drift': 'DRIFT', 'miss': ''}[item['flag']]
        lines.append(f"- {item['name']}: {item['sim']} {mark}")
    lines += ['', '## Confirm popup', '']
    popup = findings['confirm_popup']
    if popup['found']:
        lines.append(f"- detected: {popup['text']} at {popup['click_point']}")
    else:
        lines.append('- none detected')
    if findings['screen_text']:
        lines += ['', '## Screen text', '']
        for item in findings['screen_text']:
            lines.append(f"- {item['text']} {item['box']}")
    lines += ['', '## Auto-fix', '']
    for action in findings.get('fix_actions', []):
        lines.append(f"- [{action.get('status', 'pending')}] {action.get('type')}: {action.get('detail', '')}")
    with open(os.path.join(case_dir, 'analysis.md'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')


def analyze(case_dir, config=None, progressive=0):
    """Analyze a finalized error case directory.

    Returns:
        dict: findings, also written as analysis.json / analysis.md in case_dir.
    """
    frames = _read_case_frames(case_dir)
    log_path = os.path.join(case_dir, 'log.txt')
    log_text = ''
    if os.path.exists(log_path):
        with open(log_path, 'r', encoding='utf-8', errors='ignore') as f:
            log_text = f.read()
    error = parse_error(log_text)
    timeline = frame_timeline(frames)

    findings = {
        'case_dir': case_dir,
        'error': error,
        'frames': {'count': len(frames), 'progressive': progressive, **timeline},
        'page_checks': [],
        'confirm_popup': {'found': False, 'text': '', 'click_point': None},
        'screen_text': [],
        'fix_actions': [],
        'config': {},
    }
    if config is not None:
        findings['config'] = {
            'screenshot': config.Emulator_ScreenshotMethod,
            'control': config.Emulator_ControlMethod,
            'server': config.SERVER,
        }

    if frames:
        final_frame = frames[-1][1]
        waiting_set = error['waiting_set'] or []
        findings['page_checks'] = probe_page_checks(final_frame, waiting_set)
        findings['confirm_popup'] = probe_confirm_popup(final_frame)
        findings['screen_text'] = probe_screen_text(final_frame)

    write_report(case_dir, findings)
    logger.info(f'[Debug] Analysis written to {os.path.join(case_dir, "analysis.json")}')
    return findings
