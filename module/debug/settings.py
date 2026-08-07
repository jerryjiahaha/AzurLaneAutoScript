"""Debug-module settings.

Every knob is overridable via environment variables so the running ALAS can be
tuned without regenerating the config template. Defaults are conservative: the
tracker stages a candidate case only after several identical frames, and the
auto-fix only touches assets/ when the evidence is strong.
"""

import os


def _env_bool(name, default):
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in ('1', 'true', 'yes', 'on')


def _env_float(name, default):
    value = os.getenv(name)
    if value is None:
        return default
    try:
        return float(value)
    except ValueError:
        return default


# Master switch. When disabled the tracker is a passthrough and no candidate
# directory is ever created.
DEBUG_ENABLED = _env_bool('ALAS_DEBUG', True)

# Probability thresholds of the error state machine.
#  p >= THRESHOLD_STAGE: stage a candidate case dir and escalate screenshot cadence
#  p <  THRESHOLD_CLEAR: drop the candidate dir (false alarm) and reset
THRESHOLD_STAGE = _env_float('ALAS_DEBUG_STAGE', 0.35)
THRESHOLD_CLEAR = _env_float('ALAS_DEBUG_CLEAR', 0.15)

# A candidate is only staged after the screen has been static for at least this
# long (wall clock). Alternating/animated screens (highlight pulses, HP bars)
# can hold a state for ~1s, which would otherwise churn stage/clear cycles on
# every frame-count crossing of THRESHOLD_STAGE.
MIN_STAGE_TIME = _env_float('ALAS_DEBUG_MIN_STAGE_TIME', 2.5)

# Fastest screenshot interval (the user-requested 0.2s floor), used while the
# screen is changing, while the flow is interacting, and during the freeze-onset
# window (probability staged and the screen static for less than STATIC_MID_TIME).
FAST_INTERVAL = _env_float('ALAS_DEBUG_INTERVAL', 0.2)

# Per-identical-frame probability: p = 1 - STREAK_DECAY ** streak.
STREAK_DECAY = _env_float('ALAS_DEBUG_DECAY', 0.85)
TIME_UNIT = _env_float('ALAS_DEBUG_TIME_UNIT', 1.0)  # seconds per decay step

# Adaptive screenshot cadence (long-term monitoring scheme): fast while the
# screen is changing or the flow is interacting, decaying to a heartbeat while
# the screen stays static, with a fast capture window while a stuck is forming.
ACTIVITY_WINDOW = _env_float('ALAS_DEBUG_ACTIVITY_WINDOW', 2.0)      # s since last click
STATIC_MID_TIME = _env_float('ALAS_DEBUG_STATIC_MID', 5.0)           # t_same -> MID interval
STATIC_SLOW_TIME = _env_float('ALAS_DEBUG_STATIC_SLOW', 20.0)        # t_same -> SLOW interval
STATIC_MID_INTERVAL = _env_float('ALAS_DEBUG_STATIC_MID_INTERVAL', 0.5)
STATIC_SLOW_INTERVAL = _env_float('ALAS_DEBUG_STATIC_SLOW_INTERVAL', 1.0)
HEARTBEAT_INTERVAL = _env_float('ALAS_DEBUG_HEARTBEAT', 2.0)        # t_same >= STATIC_SLOW_TIME

# Action-anchored capture sequences: after every action (click/swipe/drag) the
# cadence runs at BURST_INTERVAL (4fps) for BURST_TIME, then TRAIL_INTERVAL
# (1fps) for TRAIL_TIME or until the next action, forming a coherent state
# check around each action.
BURST_TIME = _env_float('ALAS_DEBUG_BURST_TIME', 1.0)
BURST_INTERVAL = _env_float('ALAS_DEBUG_BURST_INTERVAL', 0.25)
TRAIL_TIME = _env_float('ALAS_DEBUG_TRAIL_TIME', 10.0)
TRAIL_INTERVAL = _env_float('ALAS_DEBUG_TRAIL_INTERVAL', 1.0)

# Per-task-round session archive: log/session/<task>_<ts>/ collects the action
# sequences; purged when the task succeeds, promoted into the error case when
# it fails.
SESSION_ENABLED = _env_bool('ALAS_DEBUG_SESSION', True)
SESSION_ROOT = './log/session'
SESSION_JPEG_QUALITY = 92

# Repeated-click signal: the same button clicked >= CLICK_REPEAT_LIMIT times
# pushes probability to at least CLICK_REPEAT_P (GameTooManyClick precursor).
CLICK_REPEAT_LIMIT = 6
CLICK_REPEAT_P = 0.6

# Staged candidate cases live here until confirmed or cleared.
CANDIDATE_ROOT = './log/error_candidate'

# Auto-fix rules (see module/debug/rules.py).
#  AUTOFIX_TEMPLATE: overwrite the drifting check-button asset with one cut from
#                    the stuck frame when confidence is high (sim >= 0.9 on the
#                    frozen frame and the button was in the waiting set).
#  AUTOFIX_CLICK:    attempt clicking a detected confirm popup on the live game
#                    during error handling (best-effort; the device restarts
#                    afterwards either way).
AUTOFIX_TEMPLATE = _env_bool('ALAS_DEBUG_AUTOFIX', True)
AUTOFIX_CLICK = _env_bool('ALAS_DEBUG_AUTOFIX_CLICK', False)

# Optional LLM enrichment of the case analysis (OpenAI-compatible chat
# completions). Leave ALAS_DEBUG_LLM_API_KEY unset to skip.
LLM_API_KEY = os.getenv('ALAS_DEBUG_LLM_API_KEY', '')
LLM_BASE_URL = os.getenv('ALAS_DEBUG_LLM_BASE_URL', 'https://api.openai.com/v1')
LLM_MODEL = os.getenv('ALAS_DEBUG_LLM_MODEL', 'gpt-4o-mini')
