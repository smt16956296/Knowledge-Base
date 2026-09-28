---
title: RF激光/光源报错Error code 4排查（串口线故障）
tags: [cpp, debug, solved, rf-guide, serial-comm, isvcomm, field-issue]
date: 2026-09-19
---

## 问题现象

> [!bug] 现象描述
> 现场激光突然不亮，Laser/Light 指令同时报 Error code 4，最终确认是串口线故障。

RF 激光切割引导项目（rf_guide，LaserCutGuide）现场设备**激光突然不亮**，软件日志报两条错误：==Laser close failed!Error code is 4== 和 ==Light open failed!Error code is 4==。需要判断是软件自身报错还是调用硬件接口报错。

## 排查过程

1. **定位报错代码**：全文检索报错文案，命中 `applications/laser_cut_guide/src/Sensor/sensor.cpp`（现路径 software/trunk）。报错出自 `Sensor::LaserClose()`（约 210 行）与 `Sensor::LightOpen()`（约 160 行），核心调用均为：

   ```cpp
   info_code res = ISV::ISVComm::getIntance().send(port, addr, code, memAddr, 1, write, 0, NULL);
   if (res == Comm_OK) { /* 成功日志 */ }
   else { sensorLog.appendLog(tr("Laser close failed!Error code is %1").arg(res)); }
   ```

2. **判断错误码来源**：错误文案是本软件拼的，但 **4 是外部 SDK `isvComm.dll`（版本 1.1.1.2）`send()` 的返回值** `info_code`——即软件只是如实打印底层串口通讯结果，不是软件逻辑自身判定。
3. **关键推理**：激光（功能码 3，寄存器 0x3002/0x3020）与光源（功能码 3/4，寄存器 0x3000/0x4010）**共用同一串口** port。两类指令同时返回同一错误码，说明不是单条指令问题，而是==整条串口链路或对端控制器故障==。
4. **查找错误码枚举**：isvComm.h 不在 rf_guide 仓库内，属内网 SVN 组件库（http://172.17.102.21:18080/svn/commondistrepo/software/temporary/isv_comm，经 `environment/checkout.bat` 检出），本机未检出、匿名访问认证失败，无法确认枚举名。补充线索：SDK 部署物含 ISVComm.dll + ISVCommServer.exe（通讯经该服务进程中转）。
5. **旁路验证（Simple 工具）**：现场使用 Simple 调试工具绕过上位软件直接测试能否单独点亮激光器——**起初能够点亮，随后 Simple 工具也无法点亮**。同一链路上换一个客户端软件仍复现故障，基本排除软件因素，锁定硬件链路/对端设备问题。
6. **现场验证**：更换串口线后设备恢复正常。

## 根因分析

> [!danger] 根因
> 串口线物理损坏，软件与下位控制器通讯中断；软件与控制器本身均无问题。

==串口线物理损坏==导致软件与下位机（激光/光源控制器）通讯中断，ISVComm `send()` 返回链路级错误码 4。

## 解决方案

> [!success] 修复方式
> 现场更换串口线即可恢复。

更换串口线后通讯恢复，激光正常亮起。

## 教训/预防

> [!tip] 如何避免再次踩坑
> Laser/Light 多条指令同时报同一 code=4 时优先查硬件链路，基本不用怀疑软件逻辑。

RF 项目出现 ==Laser/Light open/close failed 且多条指令同时报同一 code=4== 时，按以下优先级排查：

1. **物理链路**：串口线、转接头、控制器供电（最常见，本次即此）
2. **旁路验证**：用 Simple 工具绕过上位软件直接点激光——Simple 也点不亮即可排除软件（Simple 能点亮而软件报错才指向软件配置/串口占用）
3. **ISVCommServer.exe 进程**是否存活（通讯经它中转）
4. **日志交叉验证**：看 `Log/sensorErr_<SN>.txt` / `sensor_<SN>.txt`，若串口 open 也失败则链路断；若 open 成功仅 send 失败则偏向对端无应答
5. 最后才怀疑软件（错误码来自 SDK 返回值，软件只做透传记录）

## 项目备注

- 项目：rf_guide / LaserCutGuide（D:\Projects_Working\guide_works_rf\rf_guide）
- 关键文件：`software/trunk/applications/laser_cut_guide/src/Sensor/sensor.cpp`
- 错误码含义需查 isvComm SDK 头文件（内网 SVN isv_comm/1.1.1.2/include/isvComm.h 的 info_code 枚举）
