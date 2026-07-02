---
title: Modbus RTU sendCommand 不返回连接错误
tags: [cpp, debug, modbus, rtu, protocol, closed-not-a-bug]
date: 2026-05-11
---

## 问题现象

- **Bug 编号**：BUG2026050900405
- **场景**：BF 项目中，添加多种通讯方式（KRL TCP / Modbus RTU / 板卡）的机器人，均无法实际连接。在自动模式下切换不同机器人，点击「初始化信号」按钮。
- **预期**：全部提示「发送初始化信号失败」
- **实际**：KRL、板卡等均正常弹错误提示，唯独 Modbus RTU 通讯的 robot5 静默无提示

## 排查过程

### 第一轮：追踪客户端代码

从 `on_pushButton_initializeSignal_clicked` 出发 → `DeviceMgrHandler::initSignal(robotId)` → RPC `BFG_API_AUTO_GUIDE_MSG_ROBOT_SIGNAL_RESET`。确认 `TIP_RETURN(ret)` 宏在 `ERROR_NO` 时不弹窗，`ERROR_GENERAL` 时弹错误。初步怀疑 RTU 返回了 `ERROR_NO`。

### 第二轮：追踪服务端代码

服务端 `AutoGuideHandler::resetRobotSignal(robotId)` → `RobotMgr::resetSignal(robotId)` → `RobotVisitor::sendCommand()` → `m_robot->sendCommand(cmd)`。确认全链路对所有通讯类型**代码路径完全一致，无 commType 分支**。差异只能在 robot 组件库 `isv::robot` 内部。

### 第三轮：理论分析 + 组件确认

分析 Modbus RTU 协议特性：`sendCommand` 将数据写入保持寄存器，由主站主动轮询读取。串口 `WriteFile()` 在 OS 层面只要端口句柄有效就返回成功，不检测对端设备是否存在。对比 KRL TCP，`send()` 在未连接时会立即返回 `WSAENOTCONN`。

向 robot 组件同事确认：**Modbus RTU 的 sendCommand 确实只是写保持寄存器，不会返回连接错误。**

### 第四轮：尝试修复（走偏）

最初尝试在 `RobotVisitor` 中新增 `m_ifConnected` 标记 + `onConnect` 回调追踪连接状态，在 `sendCommand` 中做前置校验。但老沈指出：
- `onConnect` 在串口打开时即触发，不要求设备在线 → 门槛太低，拦不住
- `onSignal` 在单向发指令场景下不触发 → 会引入新 bug
- Modbus RTU 无断连回调 → 状态无法复位

最终确认在 `RobotVisitor` 层面**没有可靠代理变量能判断 Modbus RTU 设备是否在线**。

## 根因分析

**非代码缺陷，是 Modbus RTU 通讯协议的固有特性。**

调用链上 KRL（TCP）和 Modbus RTU 走完全相同的 BF 代码路径。差异仅在于 robot 组件库 `isv::robot` 内部对 `sendCommand` 的实现不同：

| 通讯方式 | sendCommand 行为 | 能否检测断连 | 返回值 |
|----------|-----------------|-------------|--------|
| KRL (TCP) | TCP send() 到已连接 socket | ✅ TCP 协议栈维护连接状态 | 未连接时返回错误 |
| Modbus RTU | WriteFile() 到串口写入保持寄存器 | ❌ OS 写缓冲区成功即返回 | 始终返回成功 |

root cause 一句话：**TCP 协议自带连接状态机，Modbus RTU 没有这个概念。**

## 解决方案

**关闭为非问题**。Modbus RTU 协议无法在发送指令时确认设备连接状态，robot 组件库行为符合设计预期。尝试在应用层通过 `onConnect` / `onSignal` 构造连接状态代理变量均不可靠——这是协议天花板，不应用应用层代码去强行弥补。

## 教训/预防

- **排查协议差异时，先确认底层库的行为边界**——这次如果早问 robot 组件同事，可以省下在 RobotVisitor 层绕弯路的半小时
- **Modbus RTU 和 TCP 的语义不对等**——不能因为上层 API 都一样就假设底层行为也一致。`sendCommand` 在 TCP 语境下是"发送 + 确认送达"，在 RTU 语境下只是"写寄存器"，是两个完全不同的操作
- **连接状态检测不等于通信检测**——`onConnect` 在 RTU 场景下只代表串口打开成功，不代表设备在线。这是串口编程的经典陷阱
- **关 bug 不等于白排查**——理解为什么不是 bug，比改一行代码更有价值

相关原理：[[modbus-rtu-communication-basics]]
