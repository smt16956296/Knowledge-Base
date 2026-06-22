---
title: 自动安装脚本 SendKeys 延时不足导致级联失败
tags: [windows, deployment, auto-install, SendKeys, mysql, mil10, solved]
date: 2025-07-11
---

## 问题现象

> [!bug] 现象描述
> 镜像自动部署过程中，MySQL 安装脚本（`input.vbs`）因 `SendKeys` 发送回车键时窗口尚未就绪，导致安装卡住；级联导致后续 MIL10 安装脚本（`auto_install_MIL.au3`）也无法顺利执行。MIL10 脚本本身也存在坐标点击易受窗口遮挡的隐患。

## 涉及脚本

### 1. MySQL 安装脚本 `input.vbs`

```vbscript
Set objShell = WScript.CreateObject("WScript.Shell") 
objShell.run """C:\Program Files (x86)\mysql-5.7.28-winx64\init.bat"""
WScript.Sleep 1000 
objShell.SendKeys "isv@1234"
WScript.Sleep 1000 
objShell.SendKeys "{ENTER}" 
WScript.Sleep 2000 
objShell.SendKeys "{ENTER}" 
WScript.Sleep 7000 
objShell.SendKeys "{ENTER}"
```

**流程**: 启动 `init.bat` → 输密码 `isv@1234` → 三次回车确认。

### 2. MIL10 安装脚本 `auto_install_MIL.au3`（AutoIt）

```autoit
#RequireAdmin
Run("./MIL10/MIL64Setup.exe")

WinWait("Matrox Imaging Setup", "MIL 10.00 R2 (build 2995) 64-bit")
Sleep(1000)

; 获取窗口坐标
Local $winPos = WinGetPos("Matrox Imaging Setup")
Local $winX = $winPos[0]
Local $winY = $winPos[1]
; 获取树形结构控件坐标（Instance 8 按钮）
Local $controlPos = ControlGetPos("Matrox Imaging Setup", "", "[CLASS:Button; INSTANCE:8]")
Local $ctrlX = $controlPos[0]
Local $ctrlY = $controlPos[1]
; 映射为屏幕绝对坐标
Local $screenX = $winX + $ctrlX + 30
Local $screenY = $winY + $ctrlY + 74 + 25

Sleep(1000)
MouseMove($screenX, $screenY)    ; ← 窗口被遮挡时会点到错误窗口
MouseClick("left")
Sleep(1000)

ControlClick("Matrox Imaging Setup", "", "[CLASS:Button; INSTANCE:1]")
Sleep(1000)
ControlClick("Matrox Imaging Setup", "", "[CLASS:Button; INSTANCE:1]")
Sleep(1000)
ControlClick("Matrox Imaging Setup", "", "[CLASS:Button; INSTANCE:3]")

WinWait("Matrox Imaging Distributed MIL Settings", "")
Sleep(1000)
ControlClick("Matrox Imaging Distributed MIL Settings", "", "[CLASS:Button; INSTANCE:1]")
Sleep(1000)

WinWait("Matrox Imaging Default Settings", "")
Sleep(1000)
ControlClick("Matrox Imaging Default Settings", "", "[CLASS:Button; INSTANCE:1]")

WinWait("Question", "")
Sleep(1000)
ControlClick("Question", "", "[CLASS:Button; INSTANCE:2]")

WinWait("Matrox Imaging Setup", "")
Sleep(1000)
ControlClick("Matrox Imaging Setup", "", "[CLASS:Button; INSTANCE:2]")
Sleep(1000)
ControlClick("Matrox Imaging Setup", "", "[CLASS:Button; INSTANCE:4]")
```

## 排查过程

### 根因链路

```
MySQL input.vbs SendKeys 延时不足
        ↓
窗口未收到完整的 {ENTER} 指令 → MySQL 初始化卡住
        ↓
MySQL 未完成 → 系统状态不符合预期
        ↓
MIL10 脚本虽然启动，但前置条件不满足
        ↓
级联故障：两个安装步骤均无法完成
```

### 第一步：MySQL 脚本延时分析

`input.vbs` 使用 `WScript.Sleep` + `SendKeys` 模拟键盘输入：

| 操作 | 延时 | 风险 |
|------|------|------|
| 启动 `init.bat` → 等待 | 1000ms | ⚠️ 窗口可能未完全初始化 |
| 发送密码 `isv@1234` | 1000ms | — |
| 第一次 `{ENTER}` | 2000ms | ⚠️ 密码验证未完成即回车 |
| 第二次 `{ENTER}` | 7000ms | ⚠️ 可能仍偏短 |
| 第三次 `{ENTER}` | 结束 | — |

> [!warning] 关键问题
> `SendKeys` 直接将按键发送到活动窗口，如果窗口尚未准备好接收输入（如对话框未弹出、焦点未到位），按键就会丢失。**延时太短是根本原因**。

### 第二步：MIL10 脚本的坐标点击隐患

```autoit
Local $screenX = $winX + $ctrlX + 30
Local $screenY = $winY + $ctrlY + 74 + 25
MouseMove($screenX, $screenY)
MouseClick("left")
```

> [!warning] 窗口遮挡导致坐标点击失败
> 这段代码先将窗口坐标 + 控件坐标 + 偏移量计算出**屏幕绝对坐标**，再用 `MouseMove` + `MouseClick` 模拟鼠标点击。如果安装过程中有任何其他窗口（如弹窗、通知、甚至前序 MySQL 留下的对话框）遮挡在 Matrox 安装窗口上方，鼠标点击就会命中遮挡窗口，导致操作失败。
>
> AutoIt 本身提供了更可靠的 `ControlClick` 可以直接向控件发送点击消息（不依赖鼠标位置），脚本中后续步骤也确实在使用 `ControlClick`。唯独树形控件的勾选操作走了坐标路线，是一个已知的设计脆弱点。

> [!danger] 根因
> **MySQL 脚本的 `Sleep` 延时不足以覆盖窗口响应时间**，导致 `SendKeys` 发送的 `{ENTER}` 按键丢失，MySQL 初始化卡住。是第一故障点。
> 
> **MIL10 脚本的坐标点击 + 级联依赖** 是第二故障点 — 即使 MySQL 成功，如果窗口被遮挡，坐标点击仍会失败。

## 解决方案

> [!success] 修复方向
> 1. **增大 MySQL `input.vbs` 延时**，确保窗口完全就绪后再 `SendKeys`
> 2. **MIL10 树形控件改用 `ControlClick`** 或 `ControlTreeView` 操作，避免绝对坐标点击

```vbscript
' input.vbs 建议修改
WScript.Sleep 1000 
objShell.SendKeys "isv@1234"
WScript.Sleep 3000     ' 原1000 → 3000，等待密码处理完成
objShell.SendKeys "{ENTER}" 
WScript.Sleep 5000     ' 原2000 → 5000，等待窗口响应
objShell.SendKeys "{ENTER}" 
WScript.Sleep 10000    ' 原7000 → 10000，留足余量
objShell.SendKeys "{ENTER}"
```

> [!tip] 更稳健的方案
> - **VBS 侧**：轮询检测窗口是否存在/标题匹配，替代固定延时
> - **AutoIt 侧**：树形控件勾选改用 `ControlTreeView` 或 `ControlClick`，避免 `MouseMove` + `MouseClick` 绝对坐标
> - **整体**：优先使用命令行静默安装（`msiexec /quiet`、`-S` 等），减少 GUI 自动化的脆弱性

## 教训/预防

> [!tip] 如何避免再次踩坑
> 1. **SendKeys 天生脆弱** — 依赖焦点窗口和时序，在无人值守安装中应优先使用命令行静默安装
> 2. **级联脚本间增加状态检查** — MIL10 脚本启动前应先确认 MySQL 安装是否完成
> 3. **固定延时 vs 条件等待** — 尽量用 `WinWait` / `ProcessWait` 替代 `Sleep`，自适应等待更可靠
> 4. **鼠标坐标点击能避则避** — `ControlClick` 直接发消息到控件，不受窗口遮挡影响，优先使用

## 参考资料

- 原始脚本：`D:\ShareCache\...\Mysql\5.7.28\input.vbs`
- 原始脚本：`D:\ShareCache\...\MIL10\10.00.2995\auto_install_MIL.au3`
