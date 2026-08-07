import numpy as np

from module.base.timer import Timer
from module.base.utils import color_similar, get_color
from module.combat.assets import *
from module.combat.combat_auto import CombatAuto
from module.combat.combat_manual import CombatManual
from module.combat.hp_balancer import HPBalancer
from module.combat.level import Level
from module.combat.submarine import SubmarineCall
from module.combat_ui.assets import *
from module.handler.auto_search import AutoSearchHandler
from module.logger import logger
from module.ocr.models import OCR_MODEL
from module.map.assets import MAP_OFFENSIVE
from module.retire.retirement import Retirement
from module.statistics.azurstats import DropImage
from module.template.assets import TEMPLATE_COMBAT_LOADING
from module.ui.assets import BACK_ARROW, EXERCISE_CHECK, MUNITIONS_CHECK

# Pause-menu quit button text per server, used by _ocr_detect_quit() to find the
# quit button via OCR instead of per-theme templates.
# The current game shows "退出战斗" (CN/TW) / "戦闘中止" (JP) / "Give Up" (EN);
# shorter variants are kept because OCR may only recognize part of the text,
# and "撤退" covers older game versions.
QUIT_TEXT_BY_SERVER = {
    'cn': ['退出战斗', '退出', '撤退'],
    'en': ['GIVEUP', 'GIVE UP', 'GIVE'],
    'jp': ['戦闘中止', '中止'],
    'tw': ['退出战斗', '退出', '撤退'],
}


class Combat(Level, HPBalancer, Retirement, SubmarineCall, CombatAuto, CombatManual, AutoSearchHandler):
    _automation_set_timer = Timer(1)
    battle_status_click_interval = 0

    def combat_appear(self):
        """
        Returns:
            bool: If enter combat.
        """
        if self.config.Campaign_UseFleetLock and not self.is_in_map():
            if self.is_combat_loading():
                return True

        if self.appear(BATTLE_PREPARATION, offset=(30, 20)):
            return True
        if self.appear(BATTLE_PREPARATION_WITH_OVERLAY, threshold=30) and self.handle_combat_automation_confirm():
            return True

        return False

    def map_offensive(self, skip_first_screenshot=True):
        """
        Pages:
            in: in_map, MAP_OFFENSIVE
            out: combat_appear
        """
        while 1:
            if skip_first_screenshot:
                skip_first_screenshot = False
            else:
                self.device.screenshot()

            if self.appear_then_click(MAP_OFFENSIVE, interval=1):
                continue
            if self.handle_combat_low_emotion():
                self.interval_reset(MAP_OFFENSIVE)
                continue
            if self.handle_retirement():
                continue

            # Break
            if self.combat_appear():
                break

    def is_combat_loading(self):
        """
        Returns:
            bool:
        """
        image = self.image_crop((0, 620, 1280, 690), copy=False)
        # note that CN/EN/TW are the same, but JP character is smaller
        similarity, button = TEMPLATE_COMBAT_LOADING.match_luma_result(image)
        if similarity > 0.85:
            loading = (button.area[0] + 38 - LOADING_BAR.area[0]) / (LOADING_BAR.area[2] - LOADING_BAR.area[0])
            logger.attr('Loading', f'{int(loading * 100)}%')
            return True
        else:
            return False

    def is_combat_executing(self):
        """
        Returns:
            Button: PAUSE button that appears
        """
        self.device.stuck_record_add(PAUSE)
        if self.config.SERVER in ['cn', 'en']:
            if PAUSE.match_luma(self.device.image, offset=(10, 10)):
                return PAUSE
        else:
            color = get_color(self.device.image, PAUSE.area)
            if color_similar(color, PAUSE.color) or color_similar(color, (238, 244, 248)):
                if np.max(self.image_crop(PAUSE_DOUBLE_CHECK, copy=False)) < 153:
                    return PAUSE
        if PAUSE_New.match_template_color(self.device.image, offset=(10, 10)):
            return PAUSE_New
        if PAUSE_Iridescent_Fantasy.match_luma(self.device.image, offset=(10, 10)):
            return PAUSE_Iridescent_Fantasy
        if PAUSE_Christmas.match_luma(self.device.image, offset=(10, 10)):
            return PAUSE_Christmas
        # PAUSE_New, PAUSE_Cyber, PAUSE_Neon look similar, check colors
        if PAUSE_Neon.match_template_color(self.device.image, offset=(10, 10)):
            return PAUSE_Neon
        if PAUSE_Cyber.match_template_color(self.device.image, offset=(10, 10)):
            return PAUSE_Cyber
        if PAUSE_HolyLight.match_template_color(self.device.image, offset=(10, 10)):
            return PAUSE_HolyLight
        # PAUSE_Pharaoh has random animation, assets should avoid the area in the middle and use match_luma
        if PAUSE_Pharaoh.match_luma(self.device.image, offset=(10, 10)):
            return PAUSE_Pharaoh
        # PAUSE_Star may get detected as PAUSE_Nurse, should before it
        if PAUSE_Star.match_luma(self.device.image, offset=(10, 10)):
            return PAUSE_Star
        if PAUSE_Nurse.match_luma(self.device.image, offset=(10, 10)):
            return PAUSE_Nurse
        # PAUSE_Devil is in red
        if PAUSE_Devil.match_template_color(self.device.image, offset=(10, 10)):
            return PAUSE_Devil
        # PAUSE_Seaside is in light blue
        if PAUSE_Seaside.match_template_color(self.device.image, offset=(10, 10)):
            return PAUSE_Seaside
        if PAUSE_Ninja.match_template_color(self.device.image, offset=(10, 10)):
            return PAUSE_Ninja
        if PAUSE_ShadowPuppetry.match_luma(self.device.image, offset=(10, 10)):
            return PAUSE_ShadowPuppetry
        if PAUSE_MaidCafe.match_template_color(self.device.image, offset=(10, 10)):
            return PAUSE_MaidCafe
        if PAUSE_Ancient.match_template_color(self.device.image, offset=(10, 10)):
            return PAUSE_Ancient
        if PAUSE_SpringInn.match_template_color(self.device.image, offset=(10, 10)):
            return PAUSE_SpringInn
        if PAUSE_ElvenVine.match_template_color(self.device.image, offset=(10, 10)):
            return PAUSE_ElvenVine
        if PAUSE_GildedReverie.match_template_color(self.device.image, offset=(10, 10)):
            return PAUSE_GildedReverie
        if PAUSE_AzureCore.match_template_color(self.device.image, offset=(10, 10)):
            return PAUSE_AzureCore
        if PAUSE_Nier.match_template_color(self.device.image, offset=(10, 10)):
            return PAUSE_Nier
        return False

    def handle_combat_quit(self, offset=(20, 20), interval=3):
        timer = self.get_interval_timer(QUIT, interval=interval)
        if not timer.reached():
            return False
        # OCR detection — works with any battle UI theme, no template extraction needed
        if self._ocr_detect_quit():
            timer.reset()
            return True
        if QUIT.match_luma(self.device.image, offset=offset):
            self.device.click(QUIT)
            timer.reset()
            return True
        if QUIT_New.match_luma(self.device.image, offset=offset):
            self.device.click(QUIT_New)
            timer.reset()
            return True
        if QUIT_Iridescent_Fantasy.match_luma(self.device.image, offset=offset):
            self.device.click(QUIT_Iridescent_Fantasy)
            timer.reset()
            return True
        # Battle UI PAUSE_Neon uses QUIT_New
        # Battle UI PAUSE_Cyber uses QUIT_New
        # [TW] QUIT_New is in bold and PAUSE_Cyber is regular weight
        if QUIT_Cyber.match_luma(self.device.image, offset=offset):
            self.device.click(QUIT_Cyber)
            timer.reset()
            return True
        if QUIT_Christmas.match_luma(self.device.image, offset=offset):
            self.device.click(QUIT_Christmas)
            timer.reset()
            return True
        # Battle UI PAUSE_HolyLight uses QUIT_New
        if QUIT_Pharaoh.match_luma(self.device.image, offset=offset):
            self.device.click(QUIT_Pharaoh)
            timer.reset()
            return True
        if QUIT_Nurse.match_luma(self.device.image, offset=offset):
            self.device.click(QUIT_Nurse)
            timer.reset()
            return True
        # Battle UI PAUSE_Devil uses QUIT_New
        if QUIT_Seaside.match_luma(self.device.image, offset=offset):
            self.device.click(QUIT_Seaside)
            timer.reset()
            return True
        if QUIT_Ninja.match_luma(self.device.image, offset=offset):
            self.device.click(QUIT_Ninja)
            timer.reset()
            return True
        if QUIT_MaidCafe.match_luma(self.device.image, offset=offset):
            self.device.click(QUIT_MaidCafe)
            timer.reset()
            return True
        if QUIT_SpringInn.match_luma(self.device.image, offset=offset):
            self.device.click(QUIT_SpringInn)
            timer.reset()
            return True
        if QUIT_GildedReverie.match_luma(self.device.image, offset=offset):
            self.device.click(QUIT_GildedReverie)
            timer.reset()
            return True
        if QUIT_Nier.match_luma(self.device.image, offset=offset):
            self.device.click(QUIT_Nier)
            timer.reset()
            return True
        return False

    @staticmethod
    def _ocr_text_lines(mask):
        """
        Group white text pixels into text line bounding boxes.

        Pause-menu button text is white, and line_split() cannot be used here
        because the translucent pause panel leaves no fully blank rows.
        Instead, group bright pixels by rows, then by columns within each row band.

        Args:
            mask (np.ndarray): bool array, shape (height, width), True on text pixels.

        Returns:
            list[tuple]: [(x1, y1, x2, y2), ...], coordinates relative to the mask.
        """
        lines = []
        # Split rows into bands, 3 blank rows end a band
        row_hit = mask.any(axis=1)
        bands = []
        in_band = False
        gap = 0
        for y, hit in enumerate(row_hit):
            if hit:
                if not in_band:
                    y1 = y
                    in_band = True
                gap = 0
            elif in_band:
                gap += 1
                if gap > 2:
                    bands.append((y1, y - 1))
                    in_band = False
        if in_band:
            bands.append((y1, len(row_hit) - 1))

        for y1, y2 in bands:
            col_hit = mask[y1:y2 + 1].any(axis=0)
            # Character gaps grow with font size; merge columns within ~1/4 of the
            # text height so characters of one word stay in a single line. The 22px
            # 720p quit text has 2-3px inter-character gaps; the old 3px limit sat
            # exactly at the split boundary, so wider-spaced themes fragmented the
            # word into per-character boxes that OCR could not read.
            gap_limit = max(4, (y2 - y1) // 4)
            in_col = False
            gap = 0
            for x, hit in enumerate(col_hit):
                if hit:
                    if not in_col:
                        x1 = x
                        in_col = True
                    gap = 0
                elif in_col:
                    gap += 1
                    if gap > gap_limit:
                        x2 = x - 1
                        if x2 - x1 >= 5 and y2 - y1 >= 8:
                            lines.append((x1, y1, x2, y2))
                        in_col = False
            if in_col:
                x2 = len(col_hit) - 1
                if x2 - x1 >= 5 and y2 - y1 >= 8:
                    lines.append((x1, y1, x2, y2))
        return lines

    def _ocr_detect_quit(self):
        """
        OCR-find and click the quit button in the pause menu.
        Returns True if quit text was found and clicked.

        This handles the pause-menu quit button ("退出战斗"/"戦闘中止"/"Give Up")
        which varies by battle UI theme. The confirmation popup after this
        (QUIT_RECONFIRM) is universal and handled separately by
        handle_combat_quit_reconfirm().
        """
        import module.config.server as server
        from module.base.utils import crop
        from module.base.button import Button

        area = QUIT_OCR_AREA.area  # (x1, y1, x2, y2)
        image = crop(self.device.image, area)
        # Quit button text is white, on colored buttons over a dimmed battle screen.
        # min(R, G, B) > 200 selects white text regardless of image channel order,
        # which differs between screenshot methods. 200 misses the anti-aliased
        # stroke cores of text downscaled to the 720p working space (measured on the
        # stuck capture: text pixels span 100-255, the cores at 150-200), leaving
        # unreadable per-character fragments, so the 720p working space needs the
        # lower 150 bound.
        mask = image.min(axis=2) > 150
        lines = self._ocr_text_lines(mask)
        if not lines:
            return False

        targets = QUIT_TEXT_BY_SERVER.get(server.server, QUIT_TEXT_BY_SERVER['cn'])
        # azur_lane is alphanumeric-only (game UI fonts); cn/jp/tw quit text is CJK,
        # so the general cnocr model is required
        lang = 'azur_lane' if server.server == 'en' else 'cnocr'
        ocr_model = OCR_MODEL.__getattribute__(lang)

        for x1, y1, x2, y2 in lines:
            line_image = np.zeros((y2 - y1 + 1, x2 - x1 + 1), dtype=np.uint8)
            line_image[mask[y1:y2 + 1, x1:x2 + 1]] = 255
            # cnocr resizes to a fixed height of 32; a slice narrower than 1/4 of
            # its height collapses to a sub-8px width and crashes mxnet's pooling
            # op (kernel size 2 exceeds input). The quit text is always wider.
            if (x2 - x1 + 1) * 32 < 8 * (y2 - y1 + 1):
                continue
            text = ocr_model.ocr_for_single_line(line_image)
            if not text:
                continue
            text_str = ''.join(text).replace(' ', '').upper()
            if any(target in text_str for target in targets):
                cx = area[0] + (x1 + x2) // 2
                cy = area[1] + (y1 + y2) // 2
                bx1, by1, bx2, by2 = area[0] + x1, area[1] + y1, area[0] + x2, area[1] + y2
                logger.info(f'OCR detected quit text "{text_str}" at ({cx}, {cy})')
                # device.click() requires a Button (random_rectangle_point(button.button));
                # a raw (cx, cy) tuple raises AttributeError, so click the text box as a
                # Button. file=None skips resource loading.
                self.device.click(Button(area=(bx1, by1, bx2, by2), color=(),
                                         button=(bx1, by1, bx2, by2), name='QUIT_OCR_AREA'))
                return True

        return False

    def handle_combat_quit_reconfirm(self, interval=2):
        # QUIT_RECONFIRM interval should shorter than QUIT,
        # so multiple retries can be made during the interval of QUIT
        if self.appear_then_click(QUIT_RECONFIRM, offset=(20, 20), interval=interval):
            # reset QUIT timer to avoid duplicate QUIT clicks canceling QUIT_RECONFIRM
            self.interval_reset(QUIT)
            return True
        return False

    def ensure_combat_oil_loaded(self):
        self.wait_until_stable(COMBAT_OIL_LOADING)

    def handle_combat_automation_confirm(self):
        if self.appear(AUTOMATION_CONFIRM_CHECK, threshold=30, interval=1):
            self.appear_then_click(AUTOMATION_CONFIRM, offset=(20, 20))
            return True

        return False

    def combat_preparation(self, balance_hp=False, emotion_reduce=False, auto='combat_auto', fleet_index=1):
        """
        Args:
            balance_hp (bool):
            emotion_reduce (bool):
            auto (str):
            fleet_index (int):
        """
        logger.info('Combat preparation.')
        self.device.stuck_record_clear()
        self.device.click_record_clear()
        skip_first_screenshot = True
        interval_set = False

        if emotion_reduce:
            self.emotion.wait(fleet_index=fleet_index)
        if balance_hp:
            self.hp_balance()

        for _ in self.loop():

            if self.appear(BATTLE_PREPARATION, offset=(20, 20)):
                if self.handle_combat_automation_set(auto=auto == 'combat_auto'):
                    continue
            if self.handle_retirement():
                continue
            if self.handle_combat_low_emotion():
                continue
            if balance_hp and self.handle_emergency_repair_use():
                continue
            if self.handle_battle_preparation():
                continue
            if self.handle_combat_automation_confirm():
                continue
            if self.handle_story_skip():
                continue
            # slow down the screenshot interval earlier
            if not interval_set:
                if self.is_combat_loading():
                    self.device.screenshot_interval_set('combat')
                    interval_set = True

            # End
            pause = self.is_combat_executing()
            if pause:
                logger.attr('BattleUI', pause)
                if emotion_reduce:
                    self.emotion.reduce(fleet_index)
                # fallback slow down if is_combat_loading() not detected
                if not interval_set:
                    self.device.screenshot_interval_set('combat')
                break

    def handle_battle_preparation(self):
        """
        Returns:
            bool:
        """
        if self.appear_then_click(BATTLE_PREPARATION, offset=(20, 20), interval=2):
            return True

        return False

    def handle_combat_automation_set(self, auto):
        """
        Args:
            auto (bool): If use auto.

        Returns:
            bool:
        """
        if not self._automation_set_timer.reached():
            return False

        if self.appear(AUTOMATION_ON):
            logger.info('[Automation] ON')
            if not auto:
                self.device.click(AUTOMATION_SWITCH)
                self.device.sleep(1)
                self._automation_set_timer.reset()
                return True

        if self.appear(AUTOMATION_OFF):
            logger.info('[Automation] OFF')
            if auto:
                self.device.click(AUTOMATION_SWITCH)
                self.device.sleep(1)
                self._automation_set_timer.reset()
                return True

        if self.handle_combat_automation_confirm():
            self._automation_set_timer.reset()
            return True

        return False

    def handle_emergency_repair_use(self):
        if not self.config.HpControl_UseEmergencyRepair:
            return False

        if self.appear_then_click(EMERGENCY_REPAIR_CONFIRM, offset=True, interval=3):
            return True
        if self.appear(BATTLE_PREPARATION, offset=(20, 20)) and self.appear(EMERGENCY_REPAIR_AVAILABLE):
            # When entering battle_preparation page (or after emergency repairing),
            # the emergency icon is active by default, even if nothing to use.
            # After a short animation, everything shows as usual.
            # Using fleet power number as a stable checker.
            # First wait for it to be non-zero, then wait for it to be stable.
            self.wait_until_disappear(MAIN_FLEET_POWER_ZERO, offset=(20, 20))
            stable_checker = Button(
                area=MAIN_FLEET_POWER_ZERO.area, color=(), button=MAIN_FLEET_POWER_ZERO.button, name='STABLE_CHECKER')
            self.wait_until_stable(stable_checker)
            if not self.appear(EMERGENCY_REPAIR_AVAILABLE):
                return False

            logger.info('EMERGENCY_REPAIR_AVAILABLE')
            if not len(self.hp):
                return False
            if max(self.hp[:3]) <= 0.001 or max(self.hp[3:]) <= 0.001:
                logger.warning(f'Invalid HP to use emergency repair: {self.hp}')
                return False

            hp = np.array(self.hp)
            hp = hp[hp > 0.001]
            if (len(hp) and np.min(hp) < self.config.HpControl_RepairUseSingleThreshold) \
                    or max(self.hp[:3]) < self.config.HpControl_RepairUseMultiThreshold \
                    or max(self.hp[3:]) < self.config.HpControl_RepairUseMultiThreshold:
                logger.info('Use emergency repair')
                self.device.click(EMERGENCY_REPAIR_AVAILABLE)
                self.interval_clear(EMERGENCY_REPAIR_CONFIRM)
                return True

        return False

    def combat_execute(self, auto='combat_auto', submarine='do_not_use', drop=None):
        """
        Args:
            auto (str): ['combat_auto', 'combat_manual', 'stand_still_in_the_middle', 'hide_in_bottom_left']
            submarine (str): ['do_not_use', 'hunt_only', 'every_combat']
            drop (DropImage):
        """
        logger.info('Combat execute')
        self.submarine_call_reset()
        self.combat_auto_reset()
        self.combat_manual_reset()
        self.device.stuck_record_clear()
        self.device.click_record_clear()
        confirm_timer = Timer(10)
        confirm_timer.start()

        for _ in self.loop():

            if not confirm_timer.reached():
                if self.handle_combat_automation_confirm():
                    continue

            if self.handle_story_skip():
                continue
            if self.handle_combat_auto(auto):
                continue
            if self.handle_combat_manual(auto):
                continue
            if auto != 'combat_auto' and self.auto_mode_checked and self.is_combat_executing():
                if self.handle_combat_weapon_release():
                    continue
            if self.handle_submarine_call(submarine):
                continue
            # bunch of popup handlers
            if self.handle_popup_confirm('COMBAT_EXECUTE'):
                continue
            if self.handle_urgent_commission():
                continue
            if self.handle_guild_popup_cancel():
                continue
            if self.handle_vote_popup():
                continue
            if self.handle_mission_popup_ack():
                continue

            # End
            if self.handle_battle_status(drop=drop) \
                    or self.handle_get_items(drop=drop):
                break

    def handle_battle_status(self, drop=None):
        """
        Args:
            drop (DropImage):

        Returns:
            bool:
        """
        if self.is_combat_executing():
            return False
        if self.appear(BATTLE_STATUS_S, interval=self.battle_status_click_interval):
            if drop:
                drop.handle_add(self)
            else:
                self.device.sleep((0.25, 0.5))
            self.device.click(BATTLE_STATUS_S)
            return True
        if self.appear(BATTLE_STATUS_A, interval=self.battle_status_click_interval):
            logger.warning('Battle status A')
            if drop:
                drop.handle_add(self)
            else:
                self.device.sleep((0.25, 0.5))
            self.device.click(BATTLE_STATUS_A)
            return True
        if self.appear(BATTLE_STATUS_B, interval=self.battle_status_click_interval):
            logger.warning('Battle Status B')
            if drop:
                drop.handle_add(self)
            else:
                self.device.sleep((0.25, 0.5))
            self.device.click(BATTLE_STATUS_B)
            return True
        if self.appear(BATTLE_STATUS_C, interval=self.battle_status_click_interval):
            logger.warning('Battle Status C')
            # raise GameStuckError('Battle status C')
            if drop:
                drop.handle_add(self)
            else:
                self.device.sleep((0.25, 0.5))
            self.device.click(BATTLE_STATUS_C)
            return True
        if self.appear(BATTLE_STATUS_D, interval=self.battle_status_click_interval):
            logger.warning('Battle Status D')
            # raise GameStuckError('Battle Status D')
            if drop:
                drop.handle_add(self)
            else:
                self.device.sleep((0.25, 0.5))
            self.device.click(BATTLE_STATUS_D)
            return True

        return False

    def handle_get_items(self, drop=None):
        """
        Args:
            drop (DropImage):

        Returns:
            bool:
        """
        if self.appear(GET_ITEMS_1, offset=5, interval=self.battle_status_click_interval):
            if drop:
                drop.handle_add(self)
            self.device.click(GET_ITEMS_1)
            self.interval_reset(BATTLE_STATUS_S)
            self.interval_reset(BATTLE_STATUS_A)
            self.interval_reset(BATTLE_STATUS_B)
            return True
        if self.appear(GET_ITEMS_2, offset=5, interval=self.battle_status_click_interval):
            if drop:
                drop.handle_add(self)
            self.device.click(GET_ITEMS_1)
            self.interval_reset(BATTLE_STATUS_S)
            self.interval_reset(BATTLE_STATUS_A)
            self.interval_reset(BATTLE_STATUS_B)
            return True
        if self.appear(GET_ITEMS_3, offset=5, interval=self.battle_status_click_interval):
            if drop:
                drop.handle_add(self)
            self.device.click(GET_ITEMS_1)
            self.interval_reset(BATTLE_STATUS_S)
            self.interval_reset(BATTLE_STATUS_A)
            self.interval_reset(BATTLE_STATUS_B)
            return True

        return False

    def handle_exp_info(self):
        """
        Returns:
            bool:
        """
        if self.is_combat_executing():
            return False
        if self.appear_then_click(EXP_INFO_S):
            self.device.sleep((0.25, 0.5))
            return True
        if self.appear_then_click(EXP_INFO_A):
            self.device.sleep((0.25, 0.5))
            return True
        if self.appear_then_click(EXP_INFO_B):
            self.device.sleep((0.25, 0.5))
            return True

        return False

    def handle_get_ship(self, drop=None):
        """
        Args:
            drop (DropImage):

        Returns:
            bool:
        """
        if self.appear_then_click(GET_SHIP, interval=1):
            if self.appear(NEW_SHIP):
                logger.info('Get a new SHIP')
                if drop:
                    drop.handle_add(self)
                self.config.GET_SHIP_TRIGGERED = True
            return True

        return False

    def handle_combat_mis_click(self):
        """
        Returns:
            bool:
        """
        if self.appear(MUNITIONS_CHECK, offset=(20, 20), interval=5):
            logger.info(f'{MUNITIONS_CHECK} -> {BACK_ARROW}')
            self.device.click(BACK_ARROW)
            return True
        if self.appear(EXERCISE_CHECK, offset=(20, 20), interval=5):
            logger.info(f'{EXERCISE_CHECK} -> {BACK_ARROW}')
            self.device.click(BACK_ARROW)
            return True

        return False

    def combat_status(self, drop=None, expected_end=None):
        """
        Args:
            drop (DropImage):
            expected_end (str, callable): with_searching, no_searching, in_stage.
        """
        logger.info('Combat status')
        logger.attr('expected_end', expected_end.__name__ if callable(expected_end) else expected_end)
        self.device.screenshot_interval_set()
        self.device.stuck_record_clear()
        self.device.click_record_clear()
        battle_status = False
        exp_info = False  # This is for the white screen bug in game
        for _ in self.loop():

            # Expected end
            if isinstance(expected_end, str):
                if expected_end == 'in_stage' and self.handle_in_stage():
                    break
                if expected_end == 'with_searching' and self.handle_in_map_with_enemy_searching(drop=drop):
                    break
                if expected_end == 'no_searching' and self.handle_in_map_no_enemy_searching(drop=drop):
                    break
                if expected_end == 'in_ui' and self.appear(BACK_ARROW, offset=(30, 30)):
                    break
            if callable(expected_end):
                if expected_end():
                    break

            if self.handle_story_skip(drop=drop):
                continue
            # Combat status
            if not exp_info and self.handle_get_ship(drop=drop):
                continue
            if self.handle_get_items(drop=drop):
                continue
            if self.handle_popup_confirm('COMBAT_STATUS'):
                if battle_status and not exp_info:
                    logger.info('Locking a new ship')
                    self.config.GET_SHIP_TRIGGERED = True
                continue
            if not battle_status:
                if not exp_info and self.handle_battle_status(drop=drop):
                    battle_status = True
                    continue
                if self.handle_exp_info():
                    exp_info = True
                    continue
            else:
                # Check exp_info first if battle_status has been clicked.
                if self.handle_exp_info():
                    exp_info = True
                    continue
                if not exp_info and self.handle_battle_status(drop=drop):
                    battle_status = True
                    continue
            # bunch of popup handlers
            if self.handle_popup_confirm('COMBAT_STATUS'):
                continue
            if self.handle_urgent_commission(drop=drop):
                continue
            if self.handle_guild_popup_cancel():
                continue
            if self.handle_vote_popup():
                continue
            if self.handle_mission_popup_ack():
                continue
            # additional handlers in combat
            if self.handle_auto_search_exit(drop=drop):
                continue
            if self.handle_combat_mis_click():
                continue

            # End
            if self.handle_in_stage():
                break
            if expected_end is None:
                if self.handle_in_map_with_enemy_searching(drop=drop):
                    break

    def combat(self, balance_hp=None, emotion_reduce=None, auto_mode=None, submarine_mode=None,
               save_get_items=None, expected_end=None, fleet_index=1):
        """
        Execute a combat.
        Will use user config if argument is None.

        Args:
            balance_hp (bool):
            emotion_reduce (bool):
            auto_mode (str): combat_auto, combat_manual, stand_still_in_the_middle, hide_in_bottom_left
            submarine_mode (str): do_not_use, hunt_only, every_combat
            save_get_items (bool, DropImage):
            expected_end (str, callable):
            fleet_index (int): 1 or 2
        """
        balance_hp = balance_hp if balance_hp is not None else self.config.HpControl_UseHpBalance
        emotion_reduce = emotion_reduce if emotion_reduce is not None else self.emotion.is_calculate
        if auto_mode is None:
            auto_mode = self.config.Fleet_Fleet1Mode if fleet_index == 1 else self.config.Fleet_Fleet2Mode
        if submarine_mode is None:
            submarine_mode = 'do_not_use'
            if self.config.Submarine_Fleet:
                submarine_mode = self.config.Submarine_Mode
        self.battle_status_click_interval = 7 if save_get_items else 0

        # if not hasattr(self, 'emotion'):
        #     self.emotion = Emotion(config=self.config)

        with self.stat.new(
                genre=self.config.campaign_name, method=self.config.DropRecord_CombatRecord
        ) as drop:
            if save_get_items is False:
                drop = None
            elif isinstance(save_get_items, DropImage):
                drop = save_get_items
            self.combat_preparation(
                balance_hp=balance_hp, emotion_reduce=emotion_reduce, auto=auto_mode, fleet_index=fleet_index)
            self.combat_execute(
                auto=auto_mode, submarine=submarine_mode, drop=drop)
            self.combat_status(
                drop=drop, expected_end=expected_end)
            # self.handle_map_after_combat_story()

        logger.info('Combat end.')
