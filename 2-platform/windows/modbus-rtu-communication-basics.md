---
title: Modbus RTU 通讯机制与连接检测盲区
tags: [cpp, modbus, rtu, serial, protocol, bf-project]
date: 2026-05-11
---

## 概念/定义

Modbus RTU（Remote Terminal Unit）是一种基于串行总线（RS-232/RS-485）的主从式工业通讯协议。在 BF 项目中，机器人通过 Modbus RTU 与工控机的 COM 口通讯，robot 组件库（`isv::robot`）封装了底层串口操作。

## 关键要点

### 协议模型

```
主站（工控机/BF 服务端）          从站（机器人 RTU 设备）
        │                              │
        │  ──── 写保持寄存器 ────→     │  （sendCommand）
        │                              │
        │  ←──── 轮询读取 ──────      │  （主站主动读）
        │                              │
```

- **主从架构**：工控机是主站，机器人是从站。所有通讯由主站发起，从站只响应
- **保持寄存器**：Modbus 的核心数据模型。robot 库的 `sendCommand` 本质上是向特定地址的保持寄存器写入数据
- **轮询机制**：主站定期轮询从站的寄存器。从站不主动上报状态

### sendCommand 的实现本质

robot 组件同事确认：**`sendCommand` 只把数据写入保持寄存器，由主站后续轮询读取，不返回连接状态。**

```cpp
// robot 库内部（简化逻辑）
int32_t sendCommand(RobotParam& cmd) {
    // 1. 将 cmd 序列化为 Modbus RTU 帧
    // 2. 通过 WriteFile() 写入 COM 口
    // 3. WriteFile 返回写入字节数 > 0 → 成功
    // 4. 不等待从站响应，不检测从站是否存在
}
```

### 为什么 TCP 能检测断连，Modbus RTU 不能

| 对比维度 | KRL (TCP) | Modbus RTU |
|----------|-----------|------------|
| 传输层 | TCP Socket | COM 口（串口） |
| 连接模型 | 面向连接（三次握手） | 无连接概念 |
| send() 行为 | 检测 socket 状态，断开返回 WSAENOTCONN | WriteFile() 写缓冲区，端口句柄有效即成功 |
| 断连检测 | ✅ 协议栈自动维护 | ❌ 无此机制 |
| 库的回调 | onConnect / onDisconnect 都有效 | onConnect 仅表示串口打开（不保证设备在线），无 onDisconnect |

核心差异：

```
TCP:   socket.connect() → socket.send() → 协议栈检测 RST/FIN → 返回错误
RTU:   CreateFile(COMx) → WriteFile(COMx) → 写入驱动缓冲区 → 返回成功
                                          ↑
                                    到这里就停了，不管对端收没收到
```

## 示例代码（BF 项目调用链）

客户端点击「初始化信号」按钮的完整调用链（所有通讯类型一致）：

```
客户端 UI
  └─ on_pushButton_initializeSignal_clicked()
       └─ METHOD_HANDLE_INVOKE<BFGC_API_DEVICE_MGR_MSG_ROBOT_INIT_SIGNAL>(m_robotId)
            └─ DeviceMgrHandler::initSignal(id)
                 └─ RPC → 服务端 AutoGuideHandler::resetRobotSignal(robotId)
                      └─ RobotMgr::resetSignal(robotId)
                           └─ RobotVisitor::sendCommand()
                                └─ m_robot->sendCommand(cmd)  ← 进 robot 库，返回因协议而异
```

## 注意事项/踩坑点

- **`onConnect` 回调不可用于 RTU 连接检测**：在 Modbus RTU 场景下，`onConnect` 在串口 `CreateFile` 成功时即触发，**不要求对端设备实际存在**。不能当作"机器人已连接"的信号
- **`onSignal` 回调有盲区**：BF 有单向发指令测试联通性的功能，机器人端不会回复。此时即使设备在线，`onSignal` 也不会触发
- **不要为 RTU 强行实现「连接检测」**：在应用层通过回调构造连接状态代理变量，都不可靠。协议层面缺失的能力，应用层无法弥补
- **协议差异不等于 bug**：同一段业务代码对 TCP 表现为"连接失败"，对 RTU 表现为"发送成功"，乍看是 bug，实质是两种协议语义的根本差异
- **COM 口独占**：串口是独占资源，两个 RTU 设备共用一个 COM 口也是常见陷阱（见 Bug 0344）

## 参考资料

- Modbus 协议规范：Modbus Application Protocol Specification V1.1b3
- robot 组件库接口：`depends/isv_platform/.../commonheaders/function/robot/robot.h`
- 相关 Bug：BUG2026050900405（关闭为非问题）、BUG2026050800344（COM 口冲突）
- 排查笔记：`3-debugging/modbus-rtu-send-success-no-connection.md`
