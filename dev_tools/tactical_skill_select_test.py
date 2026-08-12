"""Unit tests for tactical skill-select candidate filtering.

Verifies find_not_full_level_skills / find_not_full_level_skill (the OCR-driven
"which skills are trainable" logic that backs the JP class-start wizard's
try-each-skill fallback). Uses a mocked OCR; no game captures needed.

Run from repo root:  ./toolkit/python.exe dev_tools/tactical_skill_select_test.py
"""
import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import module.config.server as server
server.server = 'jp'

import module.tactical.tactical_class as tc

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


class FakeOcr:
    def __init__(self, result):
        self._result = result

    def ocr(self, image):
        return self._result


def make_self(ocr_list):
    self = object.__new__(tc.RewardTacticalClass)
    self.device = types.SimpleNamespace(image=None)
    return self, ocr_list


def run(ocr_list):
    """Run find_not_full_level_skills with the OCR mocked to `ocr_list`."""
    self = object.__new__(tc.RewardTacticalClass)
    self.device = types.SimpleNamespace(image=None)
    orig = tc.ExpOnSkillSelect
    tc.ExpOnSkillSelect = lambda **kw: FakeOcr(ocr_list)
    try:
        return self.find_not_full_level_skills(skip_first_screenshot=True)
    finally:
        tc.ExpOnSkillSelect = orig


# 3 skills; the middle/bottom are trainable, the top is maxed
skills = run(['MAX', '400/4400', '3700/4400'])
check('skips MAX, keeps exp skills', [str(s) for s in skills] == ['SKILL_0_1', 'SKILL_0_2'],
      f'{skills}')

# all maxed -> empty
check('all maxed -> empty', run(['MAX', 'MAX', 'MAX']) == [])

# empty and dash slots are not trainable
skills = run(['', '400/4400', '———l'])
check('empty + dash skipped', [str(s) for s in skills] == ['SKILL_0_1'], f'{skills}')

# single dash (—) and single dash+char variants skipped
skills = run(['—l', '—', '400/4400'])
check('single-dash variants skipped', [str(s) for s in skills] == ['SKILL_0_2'], f'{skills}')

# legacy single-skill API returns the first candidate
self = object.__new__(tc.RewardTacticalClass)
self.device = types.SimpleNamespace(image=None)
orig = tc.ExpOnSkillSelect
tc.ExpOnSkillSelect = lambda **kw: FakeOcr(['MAX', '400/4400', '3700/4400'])
try:
    first = self.find_not_full_level_skill(skip_first_screenshot=True)
finally:
    tc.ExpOnSkillSelect = orig
check('legacy API returns first trainable', str(first) == 'SKILL_0_1', f'{first}')

# legacy API returns None when nothing trainable
tc.ExpOnSkillSelect = lambda **kw: FakeOcr(['MAX', 'MAX', 'MAX'])
try:
    none = self.find_not_full_level_skill(skip_first_screenshot=True)
finally:
    tc.ExpOnSkillSelect = orig
check('legacy API None when all maxed', none is None, f'{none}')

print()
print(f'RESULT: {PASS} passed, {FAIL} failed')
raise SystemExit(1 if FAIL else 0)
