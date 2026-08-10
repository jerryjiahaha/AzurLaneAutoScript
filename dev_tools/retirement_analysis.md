# 退役流程失败——深度分析报告 + 频域修复评估

- 日期：2026-08-13
- 范围：`module/retire/*`（retirement / dock / setting / enhancement / assets）+ `module/ui/switch.py` + `module/base/button.py`
- 服务器：JP 客户端（1280×720 下采样）
- 证据源：`log/error/` 归档日志与错误帧、`log/compare/` 对照帧、实跑 `Button.match()` 复核

## 一、问题概述

退役（retirement）流程持续失败，存在**两个相互独立、且会叠加**的故障模式：

| | Issue A（高频） | Issue B（偶发） |
|---|---|---|
| 症状 | 无限点击 `COMMON_SHIP_FILTER_DISABLE` → `GameTooManyClickError` | 一键退役 0 艘 → 弹「対象艦船が存在しません」→ 重试梯子无果 → `RequestHumanTakeover` |
| 频次 | 8 个近期 case（08-10 11:40 ~ 08-13 01:05） | 4 个 case（08-08 ~ 08-11） |
| 根因类别 | 模板漂移（渲染风格差异） | 配置/逻辑冲突（用户手动 vs ALAS 强制） |
| 频域修复 | **适用（已验证）** | **不适用**（模板无漂移） |

关键交互：多数 Issue A case 在进入无限点击**之前**已先出现 Issue B 症状（「No more ships to retire」×2~3 轮重试），即：一键退役先因配置冲突退不到船（B），重试梯子期间反复调用 `dock_favourite_set()`，恰好赶上 toggle 模板漂移（A）→ 无限点击崩溃。最终报错是 A，但起点是 B。

---

## 二、Issue A：模板漂移 → 无限点击（GameTooManyClickError）

### 2.1 证据：CCOEFF 相似度表

| 模板 | 区域（jp） | CCOEFF | 相位响应（phaseCorrelate） | 结论 |
|---|---|---|---|---|
| COMMON_SHIP_FILTER_ENABLE | (712, 13, 758, 42) | 0.731 | **0.839** | 漂移带（0.5–0.85） |
| COMMON_SHIP_FILTER_DISABLE | (711, 13, 759, 42) | 0.767 | **1.157** | 漂移带（0.5–0.85） |

两态均 < 0.85（`appear` 阈值），落入漂移带。相位响应 ≥ 0.7（现有相位阈值），说明漂移是渲染风格差异（幅度/局部微移），频域可正确判别。

### 2.2 证据：错误日志时序（case 1786554314838，08-13 01:04:44 起）

```
<<< RETIREMENT >>>
Using one click retirement.
Favourite_filter set to off
[Favourite_filter] unknown          <- 01:04:44.931
[Favourite_filter] unknown          <- 重复 20+ 次，持续 30 秒
WARNING | Switch Favourite_filter has states evaluated to unknown, asset should be re-verified
Click (736, 29) @ COMMON_SHIP_FILTER_DISABLE   <- 无限点击开始，共 12 次
...
ERROR | GameTooManyClickError: Too many click for a button: COMMON_SHIP_FILTER_DISABLE
```

8/8 个近期 case 全部是 `COMMON_SHIP_FILTER_DISABLE`（'off' 态检测）。

### 2.3 根因链路

```
DOCK_FAVOURITE Switch（module/retire/dock.py:18-20）
  'on'  态 ← check_button = COMMON_SHIP_FILTER_ENABLE
  'off' 态 ← check_button = COMMON_SHIP_FILTER_DISABLE

Switch.get()（module/ui/switch.py:65-86）：两态都 match 不上 → 'unknown'
Switch.set()（module/ui/switch.py:125-178）：unknown 超时后每轮点击目标按钮
  → dock_favourite_set(False) 永远到不了 'off' → 无限点击 → GameTooManyClickError
```

放大器是 `Switch.set` 的 unknown 点击机制（`has_unknown` 标志置位后忽略 unknown 持续点击目标态）——设计意图是容忍未知新状态，但模板漂移让「已知态」也永远 unknown，于是点击永不停止。

### 2.4 频域修复评估：**适用**（已验证）

实跑真实 `Button.match()`（`appear()` 路径，offset=0、similarity=0.85）于错误帧：

| 帧 | 状态 | ENABLE cc | DISABLE cc | 相位响应 | 修复后 match |
|---|---|---|---|---|---|
| 01-05-13-385113 | toggle 静止 | 0.683 | 0.775 | 0.839 / 1.157 | **True** |
| 01-05-13-599139 | toggle 静止 | 0.683 | 0.775 | 0.839 / 1.157 | **True** |
| 01-05-13-894931 | toggle 静止 | 0.683 | 0.775 | 0.839 / 1.157 | **True** |
| 01-05-14-371433 | toggle **按压态** | 0.281 | 0.313 | < 0.5 下限，拒绝 | False（正确） |
| 01-05-14-806279 | toggle 静止 | 0.683 | 0.775 | 0.839 / 1.157 | **True** |

- 当前无 `phase_fallback` 时：5/5 全 False（`[Favourite_filter] unknown` 复现）。
- 修复后：静置帧 4/4 True；第 4 帧为点击按压瞬间（该帧与相邻帧全帧差异仅 0.05%，且差异全部集中在按钮区域，R/G 增亮 ~13——按压高亮态），按钮渲染形态真实不同，**正确地不匹配**（无幻觉）。
- 无关屏（`log/compare/now.png`、`current_tactical.png`、`old_*.png` 共 6 张）：cc ≤ 0.33，全部 False。

**结论**：频域方案可修复 Issue A。现有相位阈值 0.7 已覆盖（0.839/1.157 远高于用户提议的 0.75）；**无需**再把阈值降到 0.75——0.7~0.75 区间无新增收益且有误报风险（见 `dev_tools/matching_research.md` 的漂移带/误报分离：真阳性带 0.72~0.81，假阳性 ≤ 0.19，相位判别更干净）。

---

## 三、Issue B：一键退役 0 艘 → RequestHumanTakeover

### 3.1 证据：错误日志时序

纯 B case（1786375412903，08-10 23:23）：

```
<<< RETIREMENT >>>  Using one click retirement.
Favourite_filter set to off        <- toggle 此刻可识别（漂移未发生）
Click (705, 671) @ ONE_CLICK_RETIREMENT
No more ships to retire.           <- info_bar 检测到「対象艦船が存在しません」
Total retired round: 0
WARNING | No ship retired, trying to reset dock filter and disable favourite, then retire again
  （第 2 轮）No more ships to retire.
WARNING | No ship retired, trying to reset the first 4 quick retire settings
  Setting options RETIRE, filter_5=None
  （第 3 轮）No more ships to retire.
WARNING | No ship retired, trying to reset quick retire settings to "keep_limit_break"
  Setting options RETIRE, filter_5='keep_limit_break'
  （第 4 轮）No more ships to retire.
CRITICAL | No ship retired
CRITICAL | Please configure your "Quick Retire Options" in game, make sure it can select ships to retire
CRITICAL | Request human takeover
```

4 个 B 类 case：1786375412903、1786378904341（纯 B 到 CRITICAL）；1786175560838（B→A 混合，梯子后转无限点击）；1786333274076（B 后接 A）。其余 7 个 08-10 case 均为「B 症状（1~2 轮）→ 梯子 → A 崩溃」混合。

### 3.2 根因：配置冲突（用户手动 vs ALAS 强制）

一键退役的实际选择由**游戏内快捷退役设置**决定，ALAS 无法按稀有度自行选择，只能强制覆写该设置：

| 项 | 用户手动（游戏内，实测） | ALAS 强制（`quick_retire_setting_set`，setting.py:67-92） | 是否匹配 |
|---|---|---|---|
| 優先選択対象 1 | **SR** | R（filter_1 硬编码） | ✗ |
| 優先選択対象 2 | **R** | E（filter_2 硬编码） | ✗ |
| 優先選択対象 3 | **無**（未启用） | N（filter_3 硬编码） | ✗ |
| 第 4 项 | （未确认） | all（filter_4 硬编码） | ? |
| 第 5 项 | 两行日文：第一行最左、第二行最右（未确认映射） | 由 `OneClickRetire.KeepLimitBreak` 控制（当前 `keep_limit_break`） | ? |

ALAS 强制前 3 项为 R/E/N → **SR 不在选择范围**。用户船坞若只有 SR 可退（无 R/E/N 可退船），一键退役必然 0 艘 → 弹「対象艦船が存在しません」。

> 注：「两行日文」选项（第一行最左 = ?、第二行最右 = ?）与 filter_4/filter_5 的对应关系目前为**推断，未确认**——需一张快捷退役设置屏截图核实。无截图前本报告按「未确认」标注，不写入结论。

### 3.3 重试梯子与 'all' 兜底门控

```
_retire_handler()（retirement.py:456-486，one_click 分支）：
  首次：retire_ships_one_click()         <- 不调用 quick_retire_setting_set，用游戏内现状（用户手动配置在此即生效）
  无果 → dock_favourite_set(False) + dock_filter_set() 再试
  无果 → quick_retire_setting_set(filter_5=None)         再试
  无果 → quick_retire_setting_set(filter_5='keep_limit_break') 再试
  无果 → 仅当 OneClickRetire.KeepLimitBreak == 'do_not_keep' 才 quick_retire_setting_set('all')   <- 门控
  无果 → CRITICAL + RequestHumanTakeover
```

**'all' 兜底被门控卡死**：当前配置为 `keep_limit_break`（默认值），`'all'` 分支永不触发（retirement.py:477）。而 'all'（= 不保留重复船，连 R/E/N 之外的 SR 也会被选）正是唯一能绕开「SR 优先手动配置」的兜底。

相关配置项（module/config/config_generated.py:67）：

```
OneClickRetire_KeepLimitBreak = 'keep_limit_break'  # keep_limit_break, do_not_keep
```

i18n 帮助文案本身就提示：「If one-click retire cannot retire ships, please set to 'Don't Keep'」——即 ALAS 官方建议在此场景使用 'all'，但代码把它做成**仅当用户手动配置为 do_not_keep 才生效**，与帮助文案矛盾。

### 3.4 频域修复评估：**不适用**

退役相关模板全部 0.9+，无漂移：ONE_CLICK_RETIREMENT 0.959 / IN_RETIREMENT_CHECK 0.928 / SHIP_CONFIRM 0.923 / RETIRE_APPEAR 正常命中；`info_bar_count` 对「対象艦船が存在しません」蓝条通知（帧 y≈298）检测正确。Issue B 是配置/逻辑问题，与图像匹配无关。

---

## 四、流程期望确认（先强化 → 再退役 → 装备）

用户期望：**先强化（N 稀有度）→ 再退役（R 优先）→ 装备自动退役**。逐项核对：

| 期望 | 支持？ | 证据 |
|---|---|---|
| 先强化 | ✅ 支持 | `Retirement.RetireMode='enhance'`；enhance_ships 先于退役，日志「No ship to enhance, but dock full, will try retire」（retirement.py:419-421） |
| 强化选 **N 稀有度** | ❌ **不支持** | `_enhance_enter` 用 `dock_filter_set(extra='enhanceable', index=ship_type)`（enhancement.py:48-50），按**舰船类型**（dd/ss/cl/ca/bb/cv/repair/others）过滤，不按稀有度 |
| 退役 R 优先 | ✅ ALAS 支持 / ⚠️ 与用户冲突 | filter_1=R（setting.py），但 ALAS 强制 R 在首位，用户手动 SR 在首位 |
| 装备自动退役 | ✅ 部分支持 | 退役确认自动处理 EQUIP_CONFIRM/EQUIP_CONFIRM_2（retirement.py:90）；强化确认同样自动处理（enhancement.py:83-90）；无独立「装备出售」流程 |

---

## 五、修复方案

### Fix A（Issue A，频域兜底）——已实施

`module/retire/assets.py:7-8`：`COMMON_SHIP_FILTER_ENABLE` / `COMMON_SHIP_FILTER_DISABLE` 两个 Button 构造追加 `phase_fallback=True`（与既有 `DOCK_EMPTY` 同款）。依赖：无（`Button.match`/`match_luma` 的漂移带相位复核已实现于 `module/base/button.py:340-374`，阈值 0.7）。

### Fix B（Issue B）

- **3a. 尊重用户配置的首次尝试**：不改 `retire_ships_one_click`（首次已用游戏内现状，用户手动 SR/R 配置在首次尝试即生效）。仅当首次失败时，重试梯子才强制 R/E/N。
- **3b. 'all' 兜底放宽**（retirement.py:477）：门控 `OneClickRetire_KeepLimitBreak == 'do_not_keep'` 改为**无条件最后尝试**（多轮无果后），日志明确警告将退役满破所需重复船。副作用：与 keep_limit_break 意图相悖，但作为最后手段可腾出船坞空间，不再 `RequestHumanTakeover` 卡死。
- **3c. CRITICAL 文案补充**（retirement.py:483-485）：追加具体指引（当前快捷退役过滤未匹配到可退船；可改 KeepLimitBreak=do_not_keep 或手动调整游戏内優先選択対象）。

---

## 六、验证结果

### Fix A：`dev_tools/retire_probe.py`（见该文件）

对 `log/error/1786554314838/*.png`：
- 无兜底：5/5 帧 ENABLE/DISABLE 全 False（修复前行为，复现 unknown）。
- 修复后：静置 4 帧全 True（相位 0.839/1.157 ≥ 0.7）；按压态第 4 帧 False（cc 0.281/0.313 < 0.5 下限，正确拒绝）。
- 无关屏 6 张：全 False。

实跑：`./toolkit/python.exe dev_tools/retire_probe.py` → **RESULT: 10 passed, 0 failed**（含修复前行为对照断言）。

### 回归

`tactical_skill_select_test.py`、`tactical_wizard_test.py`、`debug_module_test.py` 全绿。

### Fix B

py_compile 通过 + 逻辑走查（3b 门控、3c 文案）；真机验证需下一次退役触发（游戏环境）：日志应出现 'all' 兜底尝试与更清晰的 CRITICAL。

---

## 七、待用户确认

1. **快捷退役设置屏截图**（愿意的话）：用于确认「两行日文」选项（第一行最左 / 第二行最右）与 filter_4 / filter_5 的映射。在此之前该项标注「未确认」。
2. **3b 的取舍**：默认采纳（'all' 作为最后手段，会退役满破所需重复船）；若用户反对，可仅保留 3c。
