# 演习自动化与撤退机制分析文档

## 一、ADB 可用性确认

### 1.1 ADB 二进制路径

- **配置位置**: `config/deploy.template.yaml` → `Deploy.Adb.AdbExecutable`
- **默认路径**: `./toolkit/Lib/site-packages/adbutils/binaries/adb.exe`
- **回退策略**: 若上述路径不存在，自动回退使用系统 PATH 中的 `adb` 命令
- **运行中 ADB 路径**: `module/device/connection.py` 中通过 `self.adb_binary` 引用，来自配置中的 `Emulator.AdbExecutable` 或自动检测

### 1.2 ADB 设备列表

- **设备发现**: `module/deploy/adb.py` 中 `AdbManager.adb_install()` 方法遍历 `adbutils.adb.iter_device()` 获取所有设备
- **忽略设备列表**:
  - `HRBDFUN` — 水冷显示器设备
  - `1234567890ABCDEF` — USB 网卡
- **连接流程**:
  1. 若 `ReplaceAdb=true`：关闭所有现有 ADB 服务器，将模拟器自带 ADB 替换为最新版
  2. 若 `AutoConnect=true`：暴力尝试连接所有可用模拟器端口
  3. 安装 uiautomator2 ATX 代理到每个设备（`127.0.0.1:7912`）
- **运行时序列**: `module/device/connection.py` → `detect_device()` → `adb_connect()` → 连接成功后记录 `AdbDevice` 及其 `serial`

### 1.3 ADB 截图与控制

当前配置（`config/alas.json`）:
- **Serial**: `emulator-5556`
- **截图方式**: `ADB_nc`（ADB 网络截图）
- **控制方式**: `minitouch`（高精度多点触控）
- **截图去抖动**: 关闭

支持的截图方式对照:
| 方法 | 实现位置 | 速度 | 说明 |
|------|----------|------|------|
| `ADB_nc` | `module/device/method/adb.py` | 快 | ADB 网络截屏 |
| `uiautomator2` | module/device/method/uiautomator2.py | 中等 | 通过 ATX 代理 |
| `scrcpy` | module/device/method/scrcpy.py | 最快 | 需要 scrcpy 服务 |
| `DroidCast` | module/device/method/droidcast.py | 中等 | 通过 DroidCast APK |
| `ascreencap` | module/device/method/ascreencap.py | 快 | 通过 adb shell screencap |
| `aScreenCap` | module/device/method/aScreenCap.py | 中等 | 通过辅助功能 |

---

## 二、演习自动化策略

### 2.1 模块结构

```
module/exercise/
├── exercise.py      # 主流程: Exercise 类（策略选择、刷新、运行循环）
├── combat.py        # 战斗子模块: ExerciseCombat 类（进入、执行、退出）
├── hp_daemon.py     # 血量监控: HpDaemon 类（HP 计算、低血量检测）
├── opponent.py      # 对手选择: OpponentChoose + Opponent 类
└── assets.py        # 资源文件定义（按钮区域、OCR 区域坐标）
```

### 2.2 继承关系

```
ModuleBase
├── HPBalancer (module/combat/hp_balancer.py)        # 战役血量平衡
├── HpDaemon (module/exercise/hp_daemon.py)          # 演习血量监控
│   └── 提供给 ExerciseCombat 使用
├── OpponentChoose (module/exercise/opponent.py)     # 对手选择逻辑
└── Combat (module/combat/combat.py)                 # 通用战斗逻辑
    └── ExerciseCombat(HpDaemon, OpponentChoose, Combat)  # 演习战斗
        └── Exercise(ExerciseCombat)                 # 演习主入口
```

### 2.3 整体流程

```
Exercise.run()
├── UI 跳转到演习页面 (page_exercise)
├── 获取当日换对手次数 (_get_opponent_change_count)
├── 获取演习策略 (_get_exercise_strategy)
│   ├── aggressive → preserve=0, 无 Admiral 限制
│   └── sun18/sat18/... → preserve=5, 带 Admiral 时段检查
├── OCR 读取演习剩余场次 (OCR_EXERCISE_REMAIN)
├── 循环执行 (while remain > preserve):
│   ├── 读取剩余次数
│   ├── 若剩余 <= preserve → break
│   ├── _exercise_once() 或 _exercise_easiest_else_exp()
│   │   ├── _opponent_fleet_check_all() — 轮询 4 个对手
│   │   ├── _opponent_sort(method) — 按策略排序
│   │   ├── _combat(opponent)
│   │   │   ├── _choose_opponent(index) — 点击对手 → 进入准备
│   │   │   ├── _combat_preparation() — 确认准备
│   │   │   ├── _combat_execute() — 战斗执行与撤退检测
│   │   │   └── 重试循环 (OpponentTrial 次)
│   │   └── 若 4 个对手均失败 → _new_opponent() 刷新
│   └── 若刷新 5 次均失败 → 退出
```

### 2.4 关键文件职责

| 文件 | 职责 |
|------|------|
| `exercise.py` | 主控逻辑：进入/退出演习、策略调度（aggressive/时段保存）、对手刷新次数跟踪 |
| `combat.py` | 战斗状态机：选择对手、准备确认、战斗中循环（血量/状态/弹窗处理）、撤退/胜利判定 |
| `hp_daemon.py` | 实时血量计算：血条识别、低血量判定与确认计时、HP 日志输出 |
| `opponent.py` | 对手数据采集：等级 OCR、战力 OCR、优先级评分（max_exp / easiest） |
| `assets.py` | 按钮和区域坐标：HP 条区域、暂停按钮、对手格子、OCR 位置等 |

---

## 三、撤退实现策略

### 3.1 血量检测算法

`HpDaemon._calculate_hp()` 方法使用 `color_bar_percentage()` 函数实现：

**算法步骤**:

1. **裁剪区域**: 根据配置的 `area` 坐标裁剪出血条区域图像
2. **反转处理（若需要）**: 攻击方血条（左侧，从右向左减少）需 `reverse=True`，防守方（右侧，从左向右减少）无需反转
3. **颜色相似度匹配**: 以预设血条颜色 `prev_color`（默认 `(239, 32, 33)` — 红色）为基准，计算每列像素的颜色相似度
4. **迭代收敛**: 从左侧逐列向右扫描，找到颜色匹配的最右列索引，然后以该列的平均颜色更新 `prev_color`，重复迭代直到颜色不再变化
5. **归一化**: `返回值 = 最终索引 / 血条总宽度`，范围 `0.0` ~ `1.0`

**关键参数**:
- `starter=2`: 跳过前 2 列，避免边缘干扰
- `threshold=30`: 颜色相似度阈值
- `reverse`：攻击方血条左对齐（从右向左减），需反转；防守方右对齐（从左向右减），不反转

### 3.2 暂停按钮检测

战斗中通过 `is_combat_executing()` 检测暂停按钮来确定 UI 主题，进而选择正确的 HP 检测区域：

**旧版 UI (PAUSE)**:
- 攻击方血条区域: `ATTACKER_HP_AREA` — `(271, 43, 586, 58)`
- 防守方血条区域: `DEFENDER_HP_AREA` — `(691, 43, 1004, 58)`
- 攻击方 `reverse=True`，防守方 `reverse=False`

**新版 UI (PAUSE_New 系列 18 种皮肤)**:
- 攻击方血条区域: `ATTACKER_HP_AREA_New` — `(266, 40, 592, 49)`
- 防守方血条区域: `DEFENDER_HP_AREA_New` — `(692, 40, 1019, 49)`
- 双方均为 `reverse=True`（血条均从右侧减少）

### 3.3 撤退按钮检测

`_combat_execute()` 中的撤退触发路径:

1. **血量检查** (`_at_low_hp`):
   - 计算 `attacker_hp` 和 `defender_hp`
   - 若防守方血量 `< 0.01`（已阵亡或被遮挡）→ 重置低血量确认计时器
   - 若己方 `0.01 < attacker_hp <= Exercise_LowHpThreshold`：
     - 等待 `LowHpConfirmWait` 时间（默认 `0.1s`）
     - 确认计时器到达 → 返回 `True`（低血量确认）
   - 若己方血量高于阈值 → 重置计时器，返回 `False`

2. **撤退执行**（`handle_combat_quit` / `handle_combat_quit_reconfirm`）:
   - 检测到低血量 → 点击暂停按钮（`pause` 坐标）打开菜单
   - 循环中检测 `QUIT` 按钮 → 点击
   - 检测 `QUIT_RECONFIRM` 确认按钮 → 点击
   - 设置 `success = False`，`end = True`
   - 回到演习主页面

### 3.4 检测方法对照表

| 检测项 | 方法 | 实现位置 | 输入 | 输出 |
|--------|------|----------|------|------|
| 己方血量 | `color_bar_percentage()` | `hp_daemon.py:_calculate_hp()` | 截图、区域坐标、`reverse=True` | `float 0~1` |
| 敌方血量 | `color_bar_percentage()` | `hp_daemon.py:_calculate_hp()` | 截图、区域坐标、`reverse=(暂停主题)` | `float 0~1` |
| 暂停按钮 | `is_combat_executing()` | `combat_ui` | 截图、暂停按钮模板 | 暂停按钮对象 / `None` |
| 撤退按钮 | `handle_combat_quit()` | `combat.py` | 截图、`QUIT` 按钮模板 | `bool`（是否成功） |
| 撤退确认 | `handle_combat_quit_reconfirm()` | `combat.py` | 截图、`QUIT_RECONFIRM` 按钮 | `bool`（是否成功） |
| 战斗结束 | `appear(BATTLE_STATUS_S/D)` | `combat.py` | 截图、S/D 评价按钮 | `bool` |
| 演习剩余次 | `OCR_EXERCISE_REMAIN.ocr()` | `exercise.py` | 截图、OCR 区域 | `int` |
| 演习期间 | `OCR_PERIOD_REMAIN.ocr()` | `exercise.py` | 截图、OCR 区域 | `timedelta` |
| 对手等级 | `Level.ocr()` | `opponent.py` | 截图、等级文字区域 | `list[int]`（6 个等级） |
| 对手战力 | `Digit.ocr()` | `opponent.py` | 截图、战力数字区域 | `list[int]`（前后排战力） |

### 3.5 配置项汇总

| 配置项 | 类型 | 默认值 | 说明 |
|--------|------|--------|------|
| `Exercise.OpponentChooseMode` | 枚举 | `max_exp` | `max_exp` / `easiest` / `easiest_else_exp` / `leftmost` |
| `Exercise.OpponentTrial` | 整数 | `1` | 每个对手最大尝试次数 |
| `Exercise.ExerciseStrategy` | 枚举 | `aggressive` | `aggressive` / `sun18` / `sat18` / ... |
| `Exercise.LowHpThreshold` | 浮点数 | `0.4` | 己方血量低于此值触发撤退（`0.0 ~ 1.0`）|
| `Exercise.LowHpConfirmWait` | 浮点数 | `0.1` | 血量低于阈值后确认等待时间（秒） |
| `Exercise.OpponentRefreshValue` | 整数 | `0` | 当日已刷新次数 |
| `HpControl.UseLowHpRetreat` | 布尔 | `false` | 战役通用低血量撤退开关 |
| `HpControl.LowHpRetreatThreshold` | 浮点数 | `0.3` | 战役撤退阈值（任意舰船血量低于此值） |

### 3.6 潜在问题

1. **1 秒检测间隔窗口**: 战斗截图间隔 1 秒，若在这 1 秒窗口内己方舰队被全灭，撤退机制来不及触发（`README_jp.md` 明确记录此限制）
2. **血条遮挡**: 角色立绘可能遮挡血条，使用 `LowHpConfirmWait` 延迟确认机制缓解
3. **防守方血量归零**: 敌方阵亡时 `defender_hp < 0.01`，此时重置低血量计时器，避免将敌方血量丢失误判为己方低血量
4. **不同 UI 主题的坐标差异**: 新版/旧版 UI 的血条区域不同，HP 检测需要根据暂停按钮识别结果选择正确区域

---

*文档生成时间: 2026-07-26*
*基于 AzurLaneAutoScript 源码分析*
