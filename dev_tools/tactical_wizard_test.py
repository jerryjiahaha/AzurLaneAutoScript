"""Unit test: JP class-start wizard skill-select state machine (try-each-skill).

Drives the REAL RewardTacticalClass.tactical_class_receive loop with a mocked
environment that simulates the A(class-confirm) <-> B(skill-select) bounce:
every 学習開始 is rejected, so the wizard should advance to the next trainable
skill on each bounce, then exit gracefully (study_finished + BACK_ARROW)
instead of re-selecting the same skill forever.

Run from repo root:  ./toolkit/python.exe dev_tools/tactical_wizard_test.py
"""
import os
import sys
from unittest.mock import Mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import module.config.server as server
server.server = 'jp'

from module.tactical.tactical_class import RewardTacticalClass
from module.tactical.assets import (
    TACTICAL_CLASS_CONFIRM, TACTICAL_SKILL_START,
)
from module.ui.assets import BACK_ARROW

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


class _LoopLimit(Exception):
    pass


class MockDevice:
    def __init__(self):
        self.clicks = []
        self._screenshots = 0

    def screenshot(self):
        self._screenshots += 1
        if self._screenshots > 40:
            raise _LoopLimit()

    def click(self, button):
        self.clicks.append(str(button))

    def sleep(self, *args, **kwargs):
        pass


class _Screen:
    """Simulates the game's screen transitions driven by clicks."""

    def __init__(self):
        self.state = 'A'  # 'A' class-confirm, 'B' skill-select, 'done' exited

    def on_click(self, name):
        if name == 'TACTICAL_CLASS_CONFIRM':
            self.state = 'B'  # confirm class -> enter skill-select
        elif name == 'TACTICAL_SKILL_START':
            self.state = 'A'  # 学習開始 rejected -> bounce back to class-confirm
        elif name == 'BACK_ARROW':
            self.state = 'done'  # leave the skill-select (wizard exit)


def make_self(skill_names):
    screen = _Screen()

    self = Mock()
    self.config = Mock()
    self.config.SERVER = 'jp'
    self.config.AddNewStudent_Enable = True
    dev = MockDevice()
    orig_click = dev.click

    def click(button):
        name = str(button)
        orig_click(button)
        screen.on_click(name)

    dev.click = click
    self.device = dev
    self._popup_offset = (20, 20)

    # skill candidates: return buttons whose str() equals the given names
    def find_skills(*a, **k):
        return [Mock(__str__=lambda s, n=n: n) for n in skill_names]
    self.find_not_full_level_skills = Mock(side_effect=find_skills)

    def appear(button, **kwargs):
        name = str(button)
        if screen.state == 'done':
            return False
        if name == 'TACTICAL_CLASS_CONFIRM':
            return screen.state == 'A'
        if name == 'TACTICAL_SKILL_START':
            return screen.state == 'B'
        if name == 'TACTICAL_START_CONFIRM':
            return False
        if name == 'TACTICAL_CLASS_START_CANCEL':
            return False
        return False

    def appear_then_click(button, **kwargs):
        name = str(button)
        if name == 'TACTICAL_CLASS_CONFIRM' and screen.state == 'A':
            self.device.click(button)
            return True
        if name == 'TACTICAL_SKILL_START' and screen.state == 'B':
            self.device.click(button)
            return True
        return False

    self.appear = Mock(side_effect=appear)
    self.appear_then_click = Mock(side_effect=appear_then_click)

    # Everything else returns False / no-op
    self.handle_rapid_training = Mock(return_value=False)
    self.handle_popup_confirm = Mock(return_value=False)
    self.handle_urgent_commission = Mock(return_value=False)
    self.handle_game_tips = Mock(return_value=False)
    self.ui_page_main_popups = Mock(return_value=False)
    self.ui_main_appear_then_click = Mock(return_value=False)
    self.dock_selected = Mock(return_value=False)
    self.select_suitable_ship = Mock(return_value=True)
    self._tactical_skill_choose = Mock(return_value=False)
    self._tactical_get_finish = Mock(return_value=False)
    self._tactical_books_choose = Mock(return_value=True)
    self.interval_reset = Mock()
    self.interval_clear = Mock()
    self.tactical_finish = None
    return self


def run_scenario(skill_names):
    self = make_self(skill_names)
    try:
        RewardTacticalClass.tactical_class_receive(self, skip_first_screenshot=True)
    except _LoopLimit:
        pass
    return self.device.clicks


# --- scenario 1: two trainable skills, both bounce -> try each, then exit
clicks = run_scenario(['SKILL_0_1', 'SKILL_0_2'])
check('tried skill 0', 'SKILL_0_1' in clicks, f'{clicks}')
check('tried skill 1 (advanced on bounce)', 'SKILL_0_2' in clicks, f'{clicks}')
check('graceful exit via BACK_ARROW', str(BACK_ARROW) in clicks or 'BACK_ARROW' in clicks, f'{clicks}')
# the key regression: must NOT re-select skill 0 forever
check('skill 0 selected at most once', clicks.count('SKILL_0_1') <= 1, f'{clicks}')

# --- scenario 2: no trainable skill -> immediate graceful exit, no 学習開始
clicks2 = run_scenario([])
check('empty: no 学習開始 clicked', 'TACTICAL_SKILL_START' not in clicks2, f'{clicks2}')
check('empty: BACK_ARROW exit', 'BACK_ARROW' in clicks2, f'{clicks2}')

# --- scenario 3: single trainable skill bounces -> try it once then exit
clicks3 = run_scenario(['SKILL_0_1'])
check('single: tried skill 0 once', clicks3.count('SKILL_0_1') == 1, f'{clicks3}')
check('single: exit via BACK_ARROW', 'BACK_ARROW' in clicks3, f'{clicks3}')

print()
print(f'RESULT: {PASS} passed, {FAIL} failed')
raise SystemExit(1 if FAIL else 0)
