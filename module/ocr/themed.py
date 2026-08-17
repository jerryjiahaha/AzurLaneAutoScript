"""Shared helpers for OCR-ing themed game UI text.

Themed buttons (custom battle UI skins, event popup skins) are not covered by
the fixed template assets. Both the popup-confirm fallback and the pause-menu
quit fallback therefore OCR the button label from a binary text mask.

Keep this module channel-order agnostic: screenshot methods in this project
historically returned either RGB or BGR depending on the method and code path,
so callers must not assume one order.
"""

import cv2
import numpy as np

from module.base.utils import crop, ocr_text_lines


def crop_native_working_area(device, area):
    """Crop the native screenshot region that corresponds to a 720p area.

    The screenshot pipeline keeps ``device.image`` normalized to 1280x720 but
    also keeps ``device.image_native`` after orientation handling. Small themed
    labels survive OCR much better from the native pixels than from the
    downscaled working image.

    Args:
        device: Device-like object with ``image_native`` and ``screen_area``.
        area (tuple[int, int, int, int]): 720p working-space area.

    Returns:
        (np.ndarray, float, float) or None: Cropped native image and
        native-pixels-per-720p-pixel scale ``(sx, sy)``. None means native
        cropping is unavailable and the caller should use ``device.image``.
    """
    native = getattr(device, 'image_native', None)
    if native is None:
        return None
    # image_native is stored unrotated. For non-zero orientation the raw
    # coordinate mapping is method-specific; keep the normalized fallback.
    if getattr(device, 'orientation', 0) != 0:
        return None
    height, width = native.shape[:2]
    if width < height or width < 1280 or height < 720:
        return None
    x1, y1, x2, y2 = getattr(device, 'screen_area', (0, 0, width, height))
    cw, ch = x2 - x1, y2 - y1
    if cw < 32 or ch < 32 or x2 > width or y2 > height:
        return None
    sx = cw / 1280.0
    sy = ch / 720.0
    nx1 = round(x1 + area[0] * sx)
    ny1 = round(y1 + area[1] * sy)
    nx2 = round(x1 + area[2] * sx)
    ny2 = round(y1 + area[3] * sy)
    if nx1 < 0 or ny1 < 0 or nx2 > width or ny2 > height or nx2 <= nx1 or ny2 <= ny1:
        return None
    return crop(native, (nx1, ny1, nx2, ny2)), sx, sy


def blue_button_masks(image):
    """Return candidate masks for a blue UI button.

    The same logical blue button becomes either hue ~106 in HSV if the image is
    RGB, or a different hue if it is BGR. Compute both interpretations and let
    the caller filter false candidates through the OCR target text.

    Args:
        image (np.ndarray): RGB or BGR image.

    Returns:
        list[np.ndarray]: Two boolean masks, one per channel-order hypothesis.
    """
    masks = []
    if image.ndim != 3:
        return masks
    for code in (cv2.COLOR_RGB2HSV, cv2.COLOR_BGR2HSV):
        hsv = cv2.cvtColor(image, code)
        mask = (
            (hsv[:, :, 0] > 95)
            & (hsv[:, :, 0] < 130)
            & (hsv[:, :, 1] > 80)
            & (hsv[:, :, 2] > 110)
        )
        masks.append(mask)
    return masks


def white_text_mask(image, threshold=150):
    """Select near-white text pixels without relying on channel order.

    White text has all channels bright, so ``min(R, G, B)`` is high regardless
    of whether the array is RGB or BGR.
    """
    if image.ndim == 2:
        return image > threshold
    return image.min(axis=2) > threshold


def white_text_masks(image):
    """Return fixed-threshold and Otsu-adaptive white text masks.

    High-resolution frames are LANCZOS-downscaled to the 720p working space,
    which shifts anti-aliased text pixel values by resolution and theme. The
    fixed 150 threshold is kept for compatibility; Otsu provides an adaptive
    second candidate that the OCR target text still has to validate.
    """
    masks = [white_text_mask(image)]
    gray = image if image.ndim == 2 else image.min(axis=2).astype(np.uint8)
    if gray.size and int(gray.min()) < int(gray.max()):
        _, otsu = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        masks.append(otsu > 0)
    return masks


def ocr_candidates_from_mask(mask, ocr_model, targets, scale=3, min_text_pixels=20):
    """Run single-line OCR on each text line of a binary mask.

    Args:
        mask (np.ndarray): Bool array, True on text pixels.
        ocr_model: Model object with ``ocr_for_single_line(line_image)``.
        targets (list[str]): Accepted substrings. Matching ignores spaces and
            case after OCR, so both ``GIVE UP`` and ``GIVEUP`` work.
        scale (float): Optional upscale factor before OCR. 720p themed labels
            are ~15-24px tall and read unreliably at native size.
        min_text_pixels (int): Masks with fewer text pixels are skipped.

    Returns:
        list[tuple[str, tuple[int, int, int, int]]]: Matched
        ``(normalized_text, (x1, y1, x2, y2))``, coordinates relative to mask.
    """
    if mask.sum() < min_text_pixels:
        return []
    lines = ocr_text_lines(mask)
    if not lines:
        return []

    targets = [str(target).replace(' ', '').upper() for target in targets]
    results = []
    for x1, y1, x2, y2 in lines:
        # Narrow fragments crash the mxnet pooling op after cnocr's internal
        # 32px-high resize. The quit/confirm labels are always wider than this.
        if (x2 - x1 + 1) * 32 < 8 * (y2 - y1 + 1):
            continue
        line_image = np.zeros((y2 - y1 + 1, x2 - x1 + 1), dtype=np.uint8)
        line_image[mask[y1:y2 + 1, x1:x2 + 1]] = 255
        if scale != 1:
            line_image = cv2.resize(line_image, None, fx=scale, fy=scale,
                                    interpolation=cv2.INTER_LANCZOS4)
        text = ocr_model.ocr_for_single_line(line_image)
        if not text:
            continue
        text_str = ''.join(text).replace(' ', '').upper()
        if any(target in text_str for target in targets):
            results.append((text_str, (x1, y1, x2, y2)))
    return results
