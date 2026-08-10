---
title: TNRS 多传感器采图 JPEG 缓存内存不释放 — 线程池保留任务捕获
tags: [cpp, debug, solved, memory, leak, threadpool, shared-ptr, windbg, tnrs]
date: 2026-08-07
---

## 问题现象

> [!bug] 现象描述
> 自测环境（`__TEST_TNRS__` 构建）每次来车→去车后，进程内存持续不降低；去车后磁盘图片已全部写完，内存仍停在峰值，长时间运行存在 OOM 风险。

- **场景**：TNRS 服务端多传感器模式自测，测试脚本周期触发来车/去车信号
- **表现**：去车后内存只涨不跌；写盘已完成仍不回落
- **铁证**：两个全内存 dump（17:26:41 与 17:27:58，间隔 77 秒），私有提交内存 **89MB → 574MB（+485MB）**

## 排查过程

### 第一步：内存增长定位（!address）

`!address /f:MEM_COMMIT` 按类型统计：

| 类型 | dump1 (17:26:41) | dump2 (17:27:58) | 结论 |
|------|------|------|------|
| MEM_PRIVATE | 89 MB | 574 MB | 🔴 全部增长在此 |
| MEM_IMAGE | 299 MB | 299 MB | 不变 |
| MEM_MAPPED | 13 MB | 13 MB | 不变 |

512KB–2MB 块从 15 块/14MB 涨到 **338 块/443MB** → 泄漏集中在私有堆的 0.5~2MB 段。

### 第二步：堆块内容鉴定（!heap + db）

- `!heap -stat -h`：主堆忙块以 **0x158xxx（≈1.38MB）** 系列为主
- `!heap -flt s 158900`：列出该大小块地址
- `db <块地址> L64`：内容头命中**标准 JPEG 文件签名** → **JPEG 编码图片实锤**

**JPEG 签名逐字节解读**（`db 0000023bb1b9f040` 实际输出）：

```
ff d8 ff e0 00 10 4a 46 49 46 00 01 01 00 00 01 00 01 00 00 ff db 00 43 ...
│  │  │  │  │  │  │  │  └──────────┬───────────┘
│  │  │  │  │  │  └──────────────── 4A 46 49 46 = ASCII "JFIF"
│  │  │  │  └────────────────────── 00 10 = APP0 段长度（16 字节）
│  │  └──────────────────────────── FF E0 = APP0 段标记
│  └─────────────────────────────── FF D8 = SOI（Start Of Image）
└────────────────────────────────── 所有 JPEG 文件的固定开头，与磁盘 .jpg 文件头完全一致
```

- `FF DB 00 43` 之后是 DQT 量化表，JPEG 文件继续
- **判定依据**：堆块以 `FF D8` 开头即完整 JPEG；未编码的原图/位图不以 `FF D8` 开头，可据此排除"原图滞留"的可能
- 通用鉴定方法（无签名场景）参见 [[windbg-smartptr-refcount-dump-analysis]] 第 4 步

### 第三步：日志对照

- 来车后 `RecognizerImpl::recognizeTrainMultiple` 以 ~15 张/秒处理图片（`recogSplit success` 日志 1143 条，最后一次来车 365 张）
- 每张图 JPEG 编码后进 `m_multiplePicCache`（去车统一落盘设计，见服务端 `recognizer_impl.cpp`）
- 17:26:29 来车 → 17:27:14 去车 → `flushMultiplePictures()` 移交 LocalStorage 写盘
- 365 张 × 1.38MB ≈ 500MB，与 dump 增量吻合

### 第四步：线程栈排除

`~*kv` 全部线程栈：LocalStorage 写盘线程空闲、无写文件帧、无死锁、无排队 → 排除"执行未完成/卡住"。

### 第五步：智能指针引用链（s -q 逐级上溯）

> [!info] 核心思想
> 用 `s -q` 在进程内存中搜索"谁持有目标指针"，逐级上溯找到滞留持有者；对象起始地址由"字段地址 − 成员偏移"推导。

完整指令与真实地址：

```
s -q <范围> 0000023b`b1b9f040          ← 搜 JPEG 数据指针（来自 !heap -flt s 158900）
  命中 d3062ba8                        ← DynPacket 对象的数据成员（旁边是大小 0x158900）

s -q <范围> 0000023b`d3062ba0          ← 搜 DynPacket 对象指针
  命中 d350d280                        ← 某条目的 encodedImage 字段地址（use_count=1）
  命中 d71c1050                        ← 另一处未计数引用

dt isv::tnrs_recognizer::MultiplePictureCache
  encodedImage @ +0x040                ← 字段在结构体中的偏移

条目指针 = d350d280 − 0x40 = 0000023b`d350d240   ← 条目对象起始地址

s -q <范围> 0000023b`d350d240          ← 搜条目指针，找持有条目的 shared_ptr
  命中 d30b8560 / d650a960             ← 两个 shared_ptr 元素 → 两份逐字节相同的向量副本
```

结论：JPEG 包 use_count=1 仅被条目持有；条目被**两份向量副本**引用（写盘链路一份 + 另一份）→ 写盘完成后条目仍不释放。

### 第六步：运行时对照实验（决定性）

- 断点实测 `m_multiplePicCache.size() == 0` → move 移交生效，排除缓存本体持有
- **手动 `join()` m_workerPool 后内存立即回落** → 线程池保留已执行完的任务对象，其捕获的 `items` 向量一直存活

## 根因分析

> [!danger] 根因
> zyxlib `ThreadPool` 保留已执行完的任务对象（任务槽被下一任务覆盖前，其按值捕获的变量不析构）；LocalStorage 写盘 lambda 按值捕获整个 `items` 向量（338 条目 ≈500MB），写盘完成后向量仍被任务对象持有 → 内存只涨不跌。

- 写盘正常完成（磁盘有图）✅
- 任务对象不销毁 → `items` 捕获不释放 → 条目引用计数不归零 → JPEG 包不释放
- 只有下一次 flush 覆盖任务槽或 `join()` 销毁池时才释放 → 观察上表现为"内存持续不降低"

## 解决方案

> [!success] 修复方式
> 在任务末尾**显式释放捕获的大数据**，不依赖任务对象销毁。

```cpp
// local_storage.cpp — 写盘完成后立即释放条目向量
m_workerPool->push([items = std::move(items), config]() mutable {
    // ...写盘循环...
    items.clear();   // 核心：任务对象即使被池保留，也只留空壳
});
```

```cpp
// recognizer_impl.cpp — 编码任务同样显式释放（同类预防）
m_encodeWorkerPool->push([this, cache, pic, ...]() mutable {
    // ...编码...
    pic = memory::Picture();
    cache.reset();
});
```

- flush 移交后对 `m_multiplePicCache` 防御性 `clear()`（通知层可能按拷贝而非移动接收参数）
- 编码计数 `m_encodePending` 递减异常安全（try/catch 包裹，防止异常跳过递减导致 flush 死等）

## 教训/预防

> [!tip] 如何避免再次踩坑
> 投给线程池的 lambda 若捕获大数据（向量/图片/条目），必须在任务末尾显式释放；"手动 join 线程池后内存回落"是线程池保留任务的判别铁证。

- 审查所有 `ThreadPool->push([...大数据捕获...])` 模式
- 引用计数分析方法参见 [[windbg-smartptr-refcount-dump-analysis]]
