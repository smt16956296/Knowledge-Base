---
title: std::promise 重复 set_value 导致服务端崩溃
tags: [cpp, debug, crash, std-library, concurrency, bf-project, solved]
date: 2026-06-02
---

## 问题现象

- **项目**：BF（BestFit）视觉引导，Rivian 现场
- **版本**：`emerg_2.3.9`，r109558，编译于 2026-03-10
- **进程**：`best_fit_server.exe`，PID 12196，已稳定运行 41 天
- **崩溃时间**：2026-06-01 09:32:40 CDT（芝加哥时间）
- **崩溃表现**：进程连续崩两次，间隔 10 秒，procdump JIT 抓取两个 Mini Dump
- **异常代码**：`e06d7363`（C++ EH Exception）
- **直接原因**：`msvcp140!std::_Throw_future_error` → `promise_already_satisfied`

## 排查过程

### 1. cdb 崩溃分析

加载 PDB（`best_fit_server_2.3.9.release.375`），`!analyze -v` 输出：

```
KERNELBASE!RaiseException+0x69
  ^ VCRUNTIME140!_CxxThrowException+0x97
  ^ msvcp140!std::_Throw_future_error+0x2d       ← 重复 set_value
  ^ best_fit_gen!std::_Associated_state::_Set_value_raw
  ^ best_fit_gen!std::promise<void>::set_value+0x35  ← 崩溃触发点
```

→ 锁定 `auto_guide_flow.cpp` 中 `m_promise.set_value()` 调用。

### 2. 代码对比分析

`onGuideStop()` 函数中，`AUTO_FLOW_ZERO` 和 `AUTO_FLOW_GUIDE` 两个分支不对称：

```cpp
// AUTO_FLOW_ZERO（有 bug）—— set_value 后没重置
if (m_autoFlowType == AUTO_FLOW_ZERO)
{
    m_promise.set_value();
    // ❌ 缺少重置
}

// AUTO_FLOW_GUIDE（正常）—— 每次都重建 promise
if (m_autoFlowType == AUTO_FLOW_GUIDE)
{
    m_promise = std::promise<void>();    // ✅ 重置
    m_future = m_promise.get_future();   // ✅ 重置
}
```

### 3. 现场日志溯源

在 `best_fit_server_20260601_092918_054.txt` 中找到关键时序：

```
09:32:32.138  onGuideStop() START  tid:71072  robot[1]
              → 发送 Cycle_End 响应
              → LOG_TRACE("end") 消失了！

09:32:33.273  SYSTEM_MODE_SET(value=1 → MANUAL)  ← 切手动
              → switchToManual() → m_flows.clear()
              → 销毁了 tid:71072 正在执行的 flow

09:32:40      💥 CRASH
```

### 4. 发现 MANUAL 模式的信号通路

`auto_guide_handler.cpp:348-357`：

```cpp
if (SYSTEM_MODE_MANUAL == m_config.systemMode)
{
    if (!m_zeroFlow) return;
    auto flow = m_zeroFlow;          // ← m_zeroFlow 没被 switchToManual() 清理！
    flow->postTask([flow, ...]() {
        flow->onGuideStop(...);      // ← 手动模式下照样执行
    });
    return;
}
```

而 `switchToManual()` 只清了 `m_flows`，未清 `m_zeroFlow`。

### 5. 时区修正

Dump 显示 `22:32:40 (UTC+8)` 是中国分析机时间，现场在芝加哥（UTC-5 CDT），实际崩溃时间为 **09:32:40**。修正在报告和通知中使用**现场时区**而非分析机时区。

## 根因分析

两层问题：

| 层 | 问题 | 位置 | 严重程度 |
|---|------|------|---------|
| **直接原因** | `AUTO_FLOW_ZERO` 分支 `set_value()` 后缺少 promise 重置 | `auto_guide_flow.cpp:470` | P0 |
| **触发条件** | `switchToManual()` 未清理 `m_zeroFlow`，手动模式下仍响应机器人引导信号 | `auto_guide_handler.cpp:739` | 加重因子 |

完整因果链：

```
切手动 → m_flows 清空 → m_zeroFlow 保留
  → 机器人继续发 GuideStop → handler 路由到 m_zeroFlow
  → m_zeroFlow 是 AUTO_FLOW_ZERO 类型
  → 第一次 set_value() 成功 → 未重置
  → 第二次 set_value() → future_error → 进程崩溃
```

## 解决方案

**Fix 1** — `auto_guide_flow.cpp:468-473`：补上 promise 重置

```cpp
if (m_autoFlowType == AUTO_FLOW_ZERO)
{
    m_promise.set_value();
    m_promise = std::promise<void>();    // 新增
    m_future = m_promise.get_future();   // 新增
}
```

**Fix 2** — `auto_guide_handler.cpp:741`：切手动时清 `m_zeroFlow`

```cpp
Ret AutoGuideHandler::switchToManual()
{
    m_flows.clear();
    m_runningFlowInfos.clear();
    m_zeroFlow.reset();    // 新增
    return ERROR_NO;
}
```

## 教训/预防

1. **`std::promise` 用完后必须重置** — 和 `std::future` 一样是消耗品，`set_value()` 后状态不可逆。写新分支时务必跟已有分支对称。
2. **模式切换要完整清理状态** — 从 AUTO → MANUAL 时，所有跟自动引导相关的对象（`m_flows` + `m_zeroFlow` + `m_runningFlowInfos`）应一并清理。
3. **`m_flows.clear()` 是危险的并发操作** — 如果 flow 上正有方法在执行（如本例的 `onGuideStop` tid:71072），直接销毁会导致 use-after-free 或未定义行为。应该先通知 flow 停止，再清理。
