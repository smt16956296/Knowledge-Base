---
title: Windows Kernel-Power Event 41 事件解读
tags: [windows, power, event-log, debugging, platform]
date: 2026-08-05
---

## 概念/定义

> [!tip] 核心思路
> Kernel-Power Event ID 41 是 Windows 在**下次开机时**记录的"上次关机不正常"事件，用于区分蓝屏重启、人为关机、睡眠故障与突发断电。

系统在异常断电/崩溃重启后，内核在下次启动时生成该事件。事件本身不携带断电瞬间的电气量，只记录"上次关机未正常完成"这一结果。

## 关键要点

- Event ID 41 由 `Microsoft-Windows-Kernel-Power` 提供，Level=关键（1），Task=63
- ==版本 8==（Windows 10 1903+）包含完整参数集，早期版本参数较少
- 事件在**下次开机时**写入，==TimeCreated 是开机时间而非断电时间==
- 断电瞬间的实际时间需配合 EventLog 6008（"上一次关机是意外的"）交叉确认

## 参数含义（Version 8）

| 参数 | 值 | 含义 |
|---|---|---|
| `BugcheckCode` | 0 | 非蓝屏；≠0 时为具体 bugcheck 码 |
| `BugcheckParameter1-4` | — | 蓝屏时的附加参数 |
| `SleepInProgress` | 0 | 非睡眠/休眠转换中掉电 |
| `PowerButtonTimestamp` | 0 | 未按电源键（≠0 表示有人按了电源键） |
| `LongPowerButtonPressDetected` | false | 未长按电源键强制关机 |
| `ConnectedStandbyInProgress` | false | 非现代待机（S0 低功耗）转换中掉电 |
| `BugcheckInfoFromEFI` | false | 固件未报告异常 |
| `Checkpoint` / `CheckpointStatus` | 0 | 非电源状态转换中断 |

## 判断流程

```
Event 41 出现
├── BugcheckCode ≠ 0 → 蓝屏崩溃（查 dump 文件定位）
├── SleepInProgress = 1 → 睡眠/休眠故障
├── PowerButtonTimestamp ≠ 0 → 人为关机（可能误按）
└── 全为 0 → 突发断电（无软件原因、无人为原因）
     ├── 外部供电问题（市电/空开/插座/接线）
     └── 内部供电问题（PSU 过载保护/主板 VRM）
```

## 能力边界

> [!warning] 41 无法区分"外部供电"vs"内部 PSU"
> 外部空开跳闸、插座接触不良、PSU 过流保护、主板 VRM 故障在 Windows 层面记录完全相同 —— 都表现为"电源瞬间消失"，41 参数全部为 0。

区分手段（需物理观察或现场实验）：

| 手段 | 外部供电问题 | 内部 PSU/主板问题 |
|---|---|---|
| 掉电瞬间 PSU 指示灯 | 灭（输入都没了） | 可能灭也可能亮 |
| 市电恢复后能否直接开机 | 能 | 常需拔电等 PSU 复位 |
| BIOS/UPS 记录（如有） | 可记录 AC loss | 无 AC loss |
| 交换供电方式实验 | 恢复正常 | 无效 |

## 关联排查要点

- 配合 **EventLog 6008**（"上一次系统的关闭是意外的"）确认断电时刻
- 配合 **WHEA-Logger** 排查：若 41 + 无 WHEA → 纯断电，非 CPU/内存硬件错误
- 配合 **应用日志**：若断电瞬间客户端/服务端日志戛然而止且无异常堆栈 → 整机掉电而非进程崩溃

## 注意事项/踩坑点

> [!warning] 41 事件数量会累积
> 每次异常断电后开机都会产生一条 41。多台机器/长时间现场，事件会很多，按 TimeCreated 排序取最后一条对应最近一次断电。

> [!warning] 时区陷阱
> evtx 导出时 `TimeCreated` 带 Z 后缀（UTC），与本地日志（如服务端日志）对比时要先对齐时区。

## 参考资料（可选）

- 关联案例：[[seres-ipc-power-loss-external-supply|赛力斯现场工控机断电排查]]
- [Microsoft Learn: Kernel-Power Event 41](https://learn.microsoft.com/en-us/windows/win32/wer/wer-settings)
