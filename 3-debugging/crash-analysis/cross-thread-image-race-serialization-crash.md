---
title: 跨线程图像数据竞争导致序列化崩溃
tags: [cpp, concurrency, crash, solved, bf, implicit-sharing, race-condition]
date: 2026-06-12
---

## 问题现象

- **触发条件**：删除 `auto_guide_flow.cpp:1396~1400` 中对 `failCaptureRecords` 的清理循环。
- **崩溃时机**：第二次 `NOTIFY_HANDLE_INVOKE<BFG_API_AUTO_GUIDE_NTF_AUTO_GUIDE_RESULT>` 调用期间（向客户端发送通知的序列化阶段）。
- **崩溃特征**：非必现但高概率，访问非法地址、堆损坏或 double-free，调试器通常停在 `isv::memory::Picture` 或 `PointCloud` 的访问/析构路径上。
- **业务背景**：自动引导流程（`AUTO_FLOW_GUIDE`）拍照失败重拍时，每次失败将完整测量数据与特征数据存入 `failCaptureRecords`。流程结束后 `measureStopPostProcess()` 需向服务端和客户端分别发送结果通知。

被删除的清理代码：

```cpp
for (auto& failRecord : res.failCaptureRecords)
{
    failRecord.featureData = {};
    failRecord.measureData = {};
}
```

## 排查过程

### 1. 确认崩溃调用栈

```
AutoGuideFlow::measureStopPostProcess()
  └─ m_extraWorker->run(lambda)
       ├─ NOTIFY_HANDLE_INVOKE<...>(robotId, data.result)          [服务端通知 ← 不崩]
       ├─ auto res = data.result;                                    [按值拷贝]
       ├─ // 清理 measureData / zeroResult
       └─ NOTIFY_HANDLE_INVOKE<...>(robotId, res)                  [客户端通知 ← 崩溃点]
            └─ JSON/RPC 序列化 AutoGuideResult
                 └─ FailCaptureRecord::measureData → ImageData → Picture 读取像素
```

### 2. 数据结构链路追踪

`FailCaptureRecord` 经多层嵌套最终触及底层图像缓冲区：

```
FailCaptureRecord
├── MeasureData → CapturePosMeatureDataMap
│   └── → PictureMeasureDataMap → PictureMeasureData
│       └── ImageData
│           ├── isv::memory::Picture image2d   ← 隐式共享
│           ├── QVector<isv::memory::Picture> image3ds
│           ├── PointCloud pointCloud
│           └── LSLSensorPictureList imageLSLs
└── FeatureData → PointFeatureDataMap
    └── → AlgFeatureLocateOutput
        ├── AlgFeatureForPCDOutput
        │   ├── PointCloud pointCloud            ← 隐式共享
        │   └── PointCloud originCloud
        └── AlgFeatureForLSLOutput → Hotspot3D
```

### 3. 为什么崩溃总出现在第二次通知（②）而非第一次（①）？

**严格来说，① 和 ② 都存在数据竞争风险**，因为两者序列化的对象内部都包含与主线程共享的 Picture/PointCloud 缓冲区。

实际观察中崩溃总落在 ②，原因是**时序概率差异**：

```
m_extraWorker lambda 执行时间线:
├─ ① NOTIFY_HANDLE_INVOKE(data.result)  ← 第一件事，主线程通常还没析构 m_data
├─ // 清理 measureData / zeroResult ...   ← 这段时间主线程可能在析构
├─ auto res = data.result
└─ ② NOTIFY_HANDLE_INVOKE(res)          ← 到这儿主线程大概率已完成析构
```

- ① 是 lambda 的**第一条语句**，此时主线程大概率还没执行到 `onGuideStop()` → `m_data = GuideCacheData()`，竞争窗口极窄。
- 等执行到 ② 时，lambda 已经消耗了 ① 的序列化时间 + 清理循环时间，主线程有充足时间完成析构，竞争窗口宽得多。
- 理论上如果主线程足够快，① 同样会崩溃 —— 只是概率低很多。

**不是"① 安全、② 危险"，而是"① 难撞上、② 几乎必撞"。**

### 4. 发现：其他清理代码覆盖范围不足

代码已对 `measureData` 和 `zeroResult.measureData` 做了清理，但 `failCaptureRecords` 是独立平行列表，未被覆盖：

```
AutoGuideResult
├── measureData              ← 已清理
├── zeroResult.measureData   ← 已清理
├── failCaptureRecords       ← ❌ 独立字段，未被清理
│   ├── [0].measureData      ← 仍包含完整图像
│   └── [0].featureData      ← 仍包含完整图像
```

## 根因分析

### 直接原因

`failCaptureRecords` 未被清空，异步序列化时访问与主线程共享的 `Picture` / `PointCloud` 底层缓冲区。

### 根本原因：隐式共享 + 非线程安全的引用计数

`isv::memory::Picture` 和 `PointCloud` 采用写时复制（COW）机制：

- **值语义，引用底层**：`failRecord.measureData = measData` 是浅拷贝，容器外壳被复制，底层图像内存块（可能数十 MB）共享同一个内部句柄/指针，仅引用计数 +1。
- **非线程安全**：COW / 引用计数的原子性通常只保护拷贝构造和赋值操作，**序列化时的深度读取**与**其他线程的析构/重置**之间缺乏同步屏障。
- **JSON 序列化触发深度遍历**：`FailCaptureRecord` 注册了 `JSON_CONVERT_REGISTER`，序列化时会逐层读取所有图像对象的内部字节流。

### 四阶段竞争条件

| 阶段 | 线程 | 操作 |
|------|------|------|
| T1 | 主线程 `m_worker` | 调用 `measureStopPostProcess()`，捕获 `data`，启动 `m_extraWorker` |
| T2 | `m_extraWorker` | ① 发送服务端通知（也有风险但时序窗口窄）；② `res = data.result`；③ 清理其他字段；④ 序列化 `res` |
| T3 | 主线程 | `onGuideStop()` → `m_data = GuideCacheData()`，析构旧数据（与 T2 并行） |
| T4 | `m_extraWorker` | 序列化 `res.failCaptureRecords` 时读取共享图像缓冲区 → **崩溃**（主线程大概率已完成析构） |

竞争结果：
- 引用计数被双方同时修改，出现撕裂（tear-down）；
- 一方先释放底层缓冲区，另一方随后访问 → **use-after-free**；
- 双方同时释放 → **double-free**。

### 为何非必现

- **时序依赖**：`m_extraWorker` 调度与主线程 `m_data` 重置并非严格交替，有时 lambda 在主线程析构前就跑完。
- **负载差异**：若 `failCaptureRecords` 为空（无重拍）或引用计数恰好是原子的，可能不立即崩溃。
- **内存布局**：堆分配器行为使 use-after-free 有时表现为静默错误。

## 解决方案

### 根因：`data` 是 `m_data` 的引用

`measureStopPostProcess()` 中 `auto& data = m_data` 声明了 `m_data` 的引用。lambda `[robotInfo, data]` 按值捕获时复制了外层结构体，但内部 Picture/PointCloud 的 COW 机制使底层缓冲区仍与主线程的 `m_data` 共享同一份内存。

### 修复策略

**②（客户端通知）— 已修复**：保留 `failCaptureRecords` 清理循环。通过将 `measureData` / `featureData` 重置为空对象，切断共享引用，序列化时不再触及跨线程共享的图像句柄。**这是高概率崩溃的直接修复。**

**①（服务端通知）— 接受残余风险**：① 是 lambda 第一条语句，执行窗口仅几毫秒。主线程在 `measureStopPostProcess()` 返回后还需走完 `guideStopProcess()` 全流程才能析构 `m_data`，实际几乎不可能在 ① 执行期间完成。在 RPC 耗时可达分钟级别的约束下，保持异步发送优先，不做过度工程化。

```cpp
// 最终代码（保留 lambda + 清理循环）：
m_extraWorker->run([robotInfo, data]()mutable->void
{
    // ① 服务端通知（残余风险可接受：执行窗口极窄，实测从未在此处崩溃）
    NOTIFY_HANDLE_INVOKE<BFGB_API_AUTO_GUIDE_NTF_AUTO_GUIDE_RESULT>(robotInfo.robotId, data.result);

    // ② 客户端通知（安全：清理循环切断了所有共享引用）
    auto res = data.result;
    // ... 清理 measureData / zeroResult ...
    for (auto& failRecord : res.failCaptureRecords)
    {
        failRecord.featureData = {};
        failRecord.measureData = {};
    }
    NOTIFY_HANDLE_INVOKE<BFG_API_AUTO_GUIDE_NTF_AUTO_GUIDE_RESULT>(robotInfo.robotId, res);
});
```

### 附加建议（可选）

1. **封装清理逻辑**：将三处"去图片化"代码（measureData / zeroResult / failCaptureRecords）提取为统一函数 `stripImageData(AutoGuideResult&)`，避免后续新增字段时遗漏。
2. **审查底层库线程安全性**：推动 `isv::memory::Picture` / `PointCloud` 使用 `std::atomic<int>` 实现线程安全引用计数，或提供显式 `clone()` / `deepCopy()` 接口。这是根治方向。
3. **若未来有全量修复需求**：在主线程将 `data.result` JSON 序列化→反序列化得到完全独立的深拷贝，再异步发送。牺牲部分主线程耗时换取线程安全。

## 教训/预防

1. **隐式共享 + 多线程 = 定时炸弹**：任何带有 COW / 引用计数的类型跨线程传递时，必须在发送线程做深拷贝或彻底切断共享引用。
2. **分优先级修复，不做过度工程化**：② 是高概率崩溃，清理代码直接修复；① 是理论风险但窗口极窄，接受残余风险比引入深拷贝/预序列化更务实。
3. **新增并行数据字段时，检查所有处理点**：`failCaptureRecords` 是后加的功能字段，清理逻辑只覆盖了主数据路径，未同步覆盖新字段，是为本次 bug 的直接原因。
4. **`auto&` 引用捕获的陷阱**：`auto& data = m_data` 声明引用，lambda `[data]` 按值捕获看起来安全（复制了外层结构），实则 Picture/PointCloud 底层缓冲区仍共享同一份内存。

## 关键文件索引

| 文件 | 行号 | 作用 |
|------|------|------|
| `auto_guide_flow.cpp` | 1396~1400 | 关键清理代码 |
| `auto_guide_flow.cpp` | 980~990 | `failCaptureRecords` 填充逻辑 |
| `param_auto_guide.h` | 40~49 | `FailCaptureRecord` 定义 |
| `param_auto_guide.h` | 92 | `AutoGuideResult::failCaptureRecords` 成员 |
| `param_auto_guide_json.h` | 12~25 | `FailCaptureRecord` JSON/RPC 序列化注册 |
| `param_alg.h` | 1096~1105 | `ImageData` 定义（含 `isv::memory::Picture`） |
| `param_alg.h` | 1184~1196 | `MeasureData` 定义 |
| `param_alg.h` | 1223~1239 | `FeatureData` 定义 |
