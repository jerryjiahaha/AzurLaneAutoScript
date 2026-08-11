# Verification harness for the embedded debug module (error tracker + case agent).
# Self-contained: uses repo assets (full 720p frames) instead of live captures.
# Run from the repo root:  ./toolkit/python.exe dev_tools/debug_module_test.py
import os
import shutil
import subprocess
import sys
import tempfile
import time

# Repo root on sys.path so `module.*` imports work from dev_tools/
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cv2
import numpy as np

import module.config.server as server
server.server = 'jp'

from module.debug import settings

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


def rng_frame(seed):
    rng = np.random.RandomState(seed)
    return rng.randint(0, 256, (720, 1280, 3), dtype=np.uint8)


def read_asset(name):
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'assets', 'jp', name)
    return cv2.cvtColor(cv2.imread(path), cv2.COLOR_BGR2RGB)


def make_case(frames, waiting_set=(), error='GameStuckError: Wait too long'):
    """Build a case dir that stands in for log/error/<ts>: frames + log.txt."""
    case = tempfile.mkdtemp(prefix='case_')
    for i, frame in enumerate(frames):
        cv2.imwrite(os.path.join(case, f'progressive_{i:04d}.png'),
                    cv2.cvtColor(frame, cv2.COLOR_RGB2BGR))
    lines = ['2026-08-12 00:00:00.000 | ERROR | ' + error + '\n']
    if waiting_set:
        lines.append("2026-08-12 00:00:01.000 | WARNING | Waiting for "
                     + str(set(waiting_set)) + '\n')
    with open(os.path.join(case, 'log.txt'), 'w', encoding='utf-8') as f:
        f.writelines(lines)
    return case


# ---------------------------------------------------------------- Part A: tracker

from module.debug.error_tracker import ErrorTracker


class StubTimer:
    def __init__(self, limit=0.3):
        self.limit = limit


class StubDevice:
    def __init__(self):
        self._screenshot_interval = StubTimer(0.3)


print('=== Part A: ErrorTracker state machine ===')
tracker = ErrorTracker()
dev = StubDevice()

# identical frames -> probability rises, candidate staged, frames saved, interval forced
identical = rng_frame(7)
for _ in range(12):
    tracker.on_screenshot(identical, device=dev)
    time.sleep(0.3)  # realistic cadence; staging requires >= MIN_STAGE_TIME static
check('p rises with static time', tracker.probability >= settings.THRESHOLD_STAGE,
      f'p={tracker.probability:.3f}')
check('candidate staged', tracker.candidate is not None)
check('candidate frames saved (staged after 2.5s static)', 1 <= tracker.candidate.frame_count <= 4,
      f'count={tracker.candidate.frame_count}')
check('freeze-onset window forces 0.2', dev._screenshot_interval.limit <= 0.2,
      f'limit={dev._screenshot_interval.limit}')
cand_path = tracker.candidate.path
check('candidate dir exists', os.path.isdir(cand_path))
check('candidate dir has pngs',
      1 <= len([f for f in os.listdir(cand_path) if f.endswith('.png')]) <= 4)

# changed frames -> probability decays, candidate deleted
for i in range(4):
    tracker.on_screenshot(rng_frame(100 + i), device=dev)
    time.sleep(0.3)
check('p decays below clear', tracker.probability < settings.THRESHOLD_CLEAR,
      f'p={tracker.probability:.3f}')
check('candidate dropped after false alarm', tracker.candidate is None)
check('candidate dir deleted', not os.path.isdir(cand_path))

# click repeat signal
for _ in range(settings.CLICK_REPEAT_LIMIT):
    tracker.on_click('SOME_BUTTON')
check('click repeat pushes probability', tracker.probability >= settings.CLICK_REPEAT_P - 1e-9,
      f'p={tracker.probability:.3f}')

# stuck reached -> p = 1.0
tracker.on_stuck_reached()
check('stuck reached sets p=1', tracker.probability == 1.0)

# finalize moves staged frames into a case dir
tracker.reset(device=dev)
for _ in range(14):
    tracker.on_screenshot(identical, device=dev)
    time.sleep(0.3)
case_dir = tempfile.mkdtemp(prefix='debug_case_')
moved = tracker.finalize(case_dir)
check('finalize moves staged frames', 0 < moved <= 14 and tracker.candidate is None, f'moved={moved}')
progressive = [f for f in os.listdir(case_dir) if f.startswith('progressive_')]
check('case dir has progressive frames', len(progressive) == moved, f'{len(progressive)} vs {moved}')
tracker.reset(device=dev)

# alternating screen (states held < MIN_STAGE_TIME) must NOT churn stage/clear
print('=== Part A2: no churn on alternating screens ===')
tracker3 = ErrorTracker()
dev3 = StubDevice()
frame_a = rng_frame(7)
frame_b = rng_frame(8)
for cycle in range(4):
    for _ in range(3):
        tracker3.on_screenshot(frame_a, device=dev3)
        time.sleep(0.3)
    for _ in range(3):
        tracker3.on_screenshot(frame_b, device=dev3)
        time.sleep(0.3)
check('alternating screen never stages', tracker3.candidate is None,
      f'p={tracker3.probability:.3f} candidate={tracker3.candidate}')

# Part A3: adaptive cadence - static decay, activity speedup, flow-limit cap
print('=== Part A3: adaptive screenshot cadence ===')
tracker4 = ErrorTracker()
dev4 = StubDevice()
static = rng_frame(9)
for i in range(9):  # 9 x 3s = 27s static -> heartbeat
    tracker4.on_screenshot(static, device=dev4)
    time.sleep(3)
check('long static decays to heartbeat', dev4._screenshot_interval.limit >= 1.9,
      f'limit={dev4._screenshot_interval.limit}')
check('static probability near 1', tracker4.probability >= 0.95,
      f'p={tracker4.probability:.3f}')
tracker4.reset(device=dev4)

# activity keeps cadence fast even on an identical screen
dev5 = StubDevice()
tracker5 = ErrorTracker()
for _ in range(3):
    tracker5.on_screenshot(static, device=dev5)
    time.sleep(0.3)
tracker5.on_click('ACTIVE_BUTTON')
tracker5.on_screenshot(static, device=dev5)
check('recent click keeps fast cadence', dev5._screenshot_interval.limit <= 0.25,
      f'limit={dev5._screenshot_interval.limit}')
tracker5.reset(device=dev5)

# combat-style flow limit (1.0s) caps the heartbeat slowdown
dev6 = StubDevice()
tracker6 = ErrorTracker()
tracker6.on_interval_set(1.0)
for i in range(9):
    tracker6.on_screenshot(static, device=dev6)
    time.sleep(3)
check('flow limit caps static slowdown', dev6._screenshot_interval.limit <= 1.0 + 1e-6,
      f'limit={dev6._screenshot_interval.limit}')
tracker6.reset(device=dev6)

# ---------------------------------------------------------------- Part B: agent

print('=== Part B: case agent on repo-asset frames ===')


def use_old_asset(button, git_ref, asset_path, temp_dir):
    """Point a check button at the pre-refresh asset (git) so the probe sees a
    genuine template drift instead of the freshly-extracted 1.0 match."""
    old = subprocess.run(['git', 'show', f'{git_ref}:{asset_path}'],
                         capture_output=True, check=True).stdout
    # Keep the original basename: Button.name derives from the file basename,
    # and the rules resolve buttons by name.
    tmp = os.path.join(temp_dir, os.path.basename(asset_path))
    with open(tmp, 'wb') as f:
        f.write(old)
    for name in ('cn', 'en', 'jp', 'tw'):
        button.raw_file[name] = tmp
    button.__dict__.pop('file', None)
    button.resource_release()
    return tmp


settings.AUTOFIX_TEMPLATE = False  # draft only during verification

from module.debug.agent import run_agent
from module.ui.assets import PRIVATE_QUARTERS_CHECK, MUNITIONS_CHECK

old_dir = tempfile.mkdtemp(prefix='old_assets_')
# The refreshed assets ARE full 720p frames of the drifted screens, so the
# frozen frame comes from the repo; the drift is reproduced by loading the
# pre-refresh template from git.
real_cases = [
    ('PQ', read_asset('ui/PRIVATE_QUARTERS_CHECK.png'), {'PRIVATE_QUARTERS_CHECK'},
     PRIVATE_QUARTERS_CHECK, 'assets/jp/ui/PRIVATE_QUARTERS_CHECK.png', (0.7, 0.8)),
    ('SHOP', read_asset('ui/MUNITIONS_CHECK.png'), {'MUNITIONS_CHECK'},
     MUNITIONS_CHECK, 'assets/jp/ui/MUNITIONS_CHECK.png', (0.65, 0.78)),
]
saved_raw_files = {}
for name, frame, waiting, button, asset_path, sim_range in real_cases:
    saved_raw_files[str(button)] = dict(button.raw_file)
    use_old_asset(button, '1fba1b5^', asset_path, old_dir)
    case = make_case([frame, frame], waiting)
    findings = run_agent(case, device=None, config=None, moved_frames=0)
    check(f'[{name}] agent ran', findings is not None)
    if findings is None:
        continue
    check(f'[{name}] analysis.json written', os.path.exists(os.path.join(case, 'analysis.json')))
    check(f'[{name}] analysis.md written', os.path.exists(os.path.join(case, 'analysis.md')))
    drifts = [i for i in findings['page_checks'] if i['flag'] == 'drift']
    check(f'[{name}] drift flagged', len(drifts) >= 1,
          f'drifts={[i["name"] for i in drifts]}')
    target = [i for i in findings['page_checks'] if i['name'] == str(button)]
    check(f'[{name}] {button} in drift band',
          len(target) == 1 and sim_range[0] <= target[0]['sim'] < sim_range[1],
          f'sim={target[0]["sim"] if target else None}')
    check(f'[{name}] extract_template action drafted',
          any(a['type'] == 'extract_template' and a['button'] == str(button)
              for a in findings['fix_actions']),
          f'actions={[a["type"] for a in findings["fix_actions"]]}')
    suggested = os.path.join(case, 'suggested_assets')
    check(f'[{name}] suggested asset written',
          os.path.exists(os.path.join(suggested, f'{button}.png')))
    shutil.rmtree(case, ignore_errors=True)

# restore the monkeypatched asset paths before Part C
for name, raw in saved_raw_files.items():
    from module.ui.page import Page
    for page in Page.iter_pages():
        b = page.check_button
        if b is not None and str(b) == name:
            b.raw_file = raw
            b.__dict__.pop('file', None)
            b.resource_release()

# themed popup case -> confirm popup detected (TACTICAL_CLASS_SETTLE carries
# the blue 定 confirm button)
case = make_case([read_asset('tactical/TACTICAL_CLASS_SETTLE.png')])
findings = run_agent(case, device=None, config=None, moved_frames=0)
check('[POPUP] agent ran', findings is not None)
if findings is not None:
    check('[POPUP] confirm popup detected', findings['confirm_popup']['found'],
          f'popup={findings["confirm_popup"]}')
    check('[POPUP] click_confirm action decided',
          any(a['type'] == 'click_confirm' for a in findings['fix_actions']))
shutil.rmtree(case, ignore_errors=True)

# ---- extract_template APPLY path (AUTOFIX_TEMPLATE=True) with a temp asset
print('=== Part B2: extract_template apply path ===')
settings.AUTOFIX_TEMPLATE = True
from module.debug import rules as rules_mod
from module.base.button import Button

tmp_asset = os.path.join(tempfile.mkdtemp(prefix='asset_'), 'TEST_CHECK.png')
test_button = Button(
    area={'cn': (128, 21, 216, 45), 'en': (128, 21, 216, 45), 'jp': (128, 21, 216, 45), 'tw': (128, 21, 216, 45)},
    color={}, button={},
    file={'cn': tmp_asset, 'en': tmp_asset, 'jp': tmp_asset, 'tw': tmp_asset},
)
orig = rules_mod._button_by_name
rules_mod._button_by_name = lambda name: test_button if name == 'TEST_CHECK' else orig(name)

final = read_asset('ui/PRIVATE_QUARTERS_CHECK.png')
pre_freeze = rng_frame(42)  # unrelated frame, must not match
case = tempfile.mkdtemp(prefix='apply_')
frames = [('pre.png', pre_freeze), ('frozen.png', final), ('frozen2.png', final)]
action = {'type': 'extract_template', 'button': 'TEST_CHECK', 'old_sim': 0.78}
status = rules_mod._apply_extract_template(action, case, frames)
check('apply writes temp asset', os.path.exists(tmp_asset), f'status={status}')
check('apply reports success', status.startswith('applied'), status)
shutil.rmtree(case, ignore_errors=True)

# specificity gate: a pre-freeze frame that differs but still matches the
# candidate region must reject (e.g. the same page a moment earlier)
case2 = tempfile.mkdtemp(prefix='apply_reject_')
shifted = np.roll(final, 3, axis=1)  # different hash, region still ~identical
frames2 = [('earlier.png', shifted), ('frozen.png', final), ('frozen2.png', final)]
action2 = {'type': 'extract_template', 'button': 'TEST_CHECK', 'old_sim': 0.78}
status2 = rules_mod._apply_extract_template(action2, case2, frames2)
check('specificity gate rejects ambiguous template', status2.startswith('skipped'), status2)
shutil.rmtree(case2, ignore_errors=True)
os.remove(tmp_asset)
shutil.rmtree(old_dir, ignore_errors=True)

# ---- Part C: repo frames + simulated error end-to-end
print('=== Part C: real stuck frames + end-to-end error ===')
tracker2 = ErrorTracker()
dev2 = StubDevice()
settings.AUTOFIX_TEMPLATE = False

# The 3 PQ stuck frames carry subtle animation noise; near-identity must still
# register them as the same screen (the exact-hash bug kept p at 0).
pq_base = read_asset('ui/PRIVATE_QUARTERS_CHECK.png')


def perturb(frame, seed, density=0.002):
    """Sparse pixel noise, modelling the game's subtle animations on a stuck
    screen (changes a handful of perceptual-hash bytes, nothing else)."""
    rng = np.random.RandomState(seed)
    out = frame.copy()
    ys, xs = np.where(rng.rand(720, 1280) < density)
    out[ys, xs] = np.clip(out[ys, xs].astype(np.int16) + rng.randint(-8, 9, (len(ys), 3)), 0, 255).astype(np.uint8)
    return out


pq_frames = [pq_base, perturb(pq_base, 1), perturb(pq_base, 2)]
for i in range(30):
    tracker2.on_screenshot(pq_frames[i % len(pq_frames)], device=dev2)
    time.sleep(0.3)
check('real animated frames raise p', tracker2.probability >= 0.7,
      f'p={tracker2.probability:.3f}')
check('candidate staged on real frames', tracker2.candidate is not None)

# screen changes (different flow) -> false alarm, candidate dropped. Feed four
# *distinct* frames: repeated identical frames legitimately re-raise p.
for i in range(4):
    tracker2.on_screenshot(rng_frame(500 + i), device=dev2)
    time.sleep(0.3)
check('real screen change clears candidate', tracker2.candidate is None)

# re-stage, then simulate the formal error path
for _ in range(30):
    tracker2.on_screenshot(pq_frames[0], device=dev2)
    time.sleep(0.3)
tracker2.on_stuck_reached()
check('stuck reached confirms', tracker2.probability == 1.0)
case = tempfile.mkdtemp(prefix='e2e_')  # stands in for log/error/<ts>
moved = tracker2.finalize(case)
findings = run_agent(case, device=None, config=None, moved_frames=moved)
check('e2e agent ran', findings is not None)
if findings is not None:
    check('e2e frames recorded', findings['frames']['count'] >= 3,
          f"count={findings['frames']['count']}")
    check('e2e progressive recorded', findings['frames']['progressive'] == moved)
    check('e2e frozen detected', findings['frames'].get('frozen'),
          f"timeline={findings['frames']}")
    pq_match = [i for i in findings['page_checks'] if i['name'] == 'PRIVATE_QUARTERS_CHECK']
    check('e2e PQ check matches refreshed asset',
          len(pq_match) == 1 and pq_match[0]['flag'] == 'match',
          f'{pq_match[0] if pq_match else None}')
shutil.rmtree(case, ignore_errors=True)
tracker2.reset(device=dev2)

# ---- Part D: task-round session archive (action-anchored sequences)
print('=== Part D: task-round session archive ===')
tracker7 = ErrorTracker()
dev7 = StubDevice()
tracker7.start_session('TestTask')
frame_x = rng_frame(70)
frame_y = rng_frame(71)
tracker7.on_screenshot(frame_x, device=dev7)
tracker7.on_click('BTN', image=frame_x)          # pre-action frame archived
time.sleep(0.3)
tracker7.on_screenshot(frame_y, device=dev7)     # post
time.sleep(0.3)
tracker7.on_screenshot(frame_y, device=dev7)     # burst 1, deduped (same as post)
time.sleep(0.3)
tracker7.on_screenshot(rng_frame(72), device=dev7)  # burst 2
session_path = tracker7.session.path
files = os.listdir(session_path)
check('pre frame archived', any(f.endswith('_pre.jpg') for f in files), f'{sorted(files)}')
check('post frame archived', any('_post' in f for f in files), f'{sorted(files)}')
check('burst frames archived', any('_b' in f for f in files), f'{sorted(files)}')
check('dedup skips unchanged burst frame',
      len([f for f in files if '_post' in f or '_b' in f]) == 2, f'{sorted(files)}')
tracker7.end_session(success=True)
check('session purged on success', not os.path.isdir(session_path))

# failure path: session kept, finalize promotes it into the error case
tracker7.start_session('FailTask')
tracker7.on_screenshot(frame_x, device=dev7)
tracker7.on_click('BTN', image=frame_x)
time.sleep(0.3)
tracker7.on_screenshot(rng_frame(80), device=dev7)
session_path2 = tracker7.session.path
tracker7.end_session(success=False)
check('failed session kept on disk', os.path.isdir(session_path2))
case7 = tempfile.mkdtemp(prefix='session_case_')
tracker7.finalize(case7)
check('finalize promotes session into case',
      os.path.isdir(os.path.join(case7, 'session_archive')))
shutil.rmtree(case7, ignore_errors=True)
tracker7.reset(device=dev7)

# cadence: burst (0.25s) right after an action, trail (1.0s) after BURST_TIME
tracker8 = ErrorTracker()
dev8 = StubDevice()
tracker8.on_screenshot(frame_x, device=dev8)
tracker8.on_click('BTN', image=frame_x)
tracker8.on_screenshot(frame_x, device=dev8)
check('burst cadence 0.25 right after action',
      dev8._screenshot_interval.limit <= 0.25 + 1e-9,
      f'limit={dev8._screenshot_interval.limit}')
time.sleep(1.3)  # past BURST_TIME
tracker8.on_screenshot(frame_x, device=dev8)
check('trail cadence 1.0 after burst',
      0.9 <= dev8._screenshot_interval.limit <= 1.1,
      f'limit={dev8._screenshot_interval.limit}')
tracker8.reset(device=dev8)

# Part D2: ambiguity guard - a frame matching 2+ page checks extracts nothing
print('=== Part D2: extract_template ambiguity guard ===')
from module.debug.rules import decide

fake_findings = {
    'page_checks': [
        {'name': 'ALPHA_CHECK', 'page': 'page_alpha', 'area': (1, 2, 3, 4), 'sim': 0.55,
         'flag': 'drift', 'in_waiting_set': True},
        {'name': 'BETA_CHECK', 'page': 'page_beta', 'area': (5, 6, 7, 8), 'sim': 0.72,
         'flag': 'drift', 'in_waiting_set': True},
    ],
    'confirm_popup': {'found': False, 'text': '', 'click_point': None},
}
acts = decide(fake_findings, [])
check('ambiguous frame extracts nothing',
      all(a.get('status', '').startswith('skipped: ambiguous') for a in acts),
      f'{acts}')
check('single-drift frame still extracts',
      any(a['type'] == 'extract_template' and 'status' not in a
          for a in decide({'page_checks': [
              {'name': 'ALPHA_CHECK', 'page': 'page_alpha', 'area': (1, 2, 3, 4), 'sim': 0.55,
               'flag': 'drift', 'in_waiting_set': True}],
              'confirm_popup': {'found': False, 'text': '', 'click_point': None}}, [])),
      'single drift should propose extraction')

print()
print(f'RESULT: {PASS} passed, {FAIL} failed')
raise SystemExit(1 if FAIL else 0)
