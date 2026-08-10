---
title: 从 Dump 分析智能指针引用计数 — WinDbg 定位滞留持有者
tags: [cpp, debug, windbg, memory, shared-ptr, dump-analysis]
date: 2026-08-07
---

## 适用场景

> [!tip] 核心思路
> 内存不释放时，先定位增长的内存是什么（大小/内容），再用 `s -q` 逐级上溯指针引用链，找到"谁还在持有"——引用计数非空即滞留持有者。

## 前置条件

- 全内存 dump（User Mini Dump File with Full Memory）
- PDB 符号：`-y <pdb目录>` 指定
- cdb 调用模板：`cdb -z dump.dmp -y <pdb> -c "命令;q" -logo out.txt`
- 中文路径建议先拷贝为 ASCII 路径（cdb 对中文路径支持不稳定）

## 逐步指令

### 1. 内存分布定位

```
!address /f:MEM_COMMIT
```

按类型/大小统计（可写脚本分桶），对比两个时点 dump → 定位增长在 MEM_PRIVATE 的哪个尺寸段。

### 2. 堆块大小聚合

```
!heap -stat -h
```

主堆忙块按大小分组 → 找出主导尺寸（如 0x158xxx ≈ 1.38MB）。

### 3. 枚举特定大小块

```
!heap -flt s 158900
```

列出该尺寸所有块地址（`busy VirtualAlloc` = 已分配状态）。

### 4. 内容鉴定

```
db <块地址> L64
```

堆块类型从以下途径逐层确认，核心是**引用链 + PDB 类型**（详见第 5 步）：

- `s -q` 上溯到持有者对象，用 `dt` 打印类型布局即可确定身份，与内容无关

辅助手段：

1. **尺寸 × 数量对照业务计数** — 主导块大小 × 数量 vs 图片数/日志条数/对象数，先缩小范围
2. **结构特征** — 块内 vtable 指针指向的模块（类签名）、指向已知堆对象的指针（容器关系）
3. **字符串搜索** — 疑似字符串块用 `s -a`（ASCII）/ `s -u`（UTF-16）
4. **分配调用栈** — gflags 开启 pageheap 后 `!heap -p -a` 直接给出分配点
5. **文件签名/魔数** — 如 JPEG 以 `FF D8` 开头、PNG 以 `89 50 4E 47` 开头；具体签名字节与逐字节解读见对应案例笔记（如 [[tnrs-multisensor-jpeg-cache-threadpool-retention]] 第二步）

### 5. 引用链上溯（核心步骤）

```
s -q 0x<起始地址> L?0x<搜索长度> 0x<目标指针>
```

在进程内存范围搜索 qword 等于目标指针的位置 → 找到持有者。逐级上溯：

```
JPEG数据指针 → DynPacket对象 → cache条目encodedImage成员 → 持有条目的向量 → ...
```

每级搜到后，用 `db` 看持有者周围的布局，识别它是什么对象/容器的哪个字段。对象起始地址由"字段地址 − 成员偏移"推导（字段地址来自上一级 `s -q`，偏移来自 `dt`）。

完整指令与真实地址示例见案例笔记 [[tnrs-multisensor-jpeg-cache-threadpool-retention]] 第五步。

### 6. 结构布局确认

```
dt isv::tnrs_recognizer::MultiplePictureCache
```

用 PDB 类型信息确认对象成员偏移（如 `encodedImage` 在 +0x040），从而识别持有者是哪个字段。

### 7. 读引用计数

- **std::shared_ptr 控制块**（MSVC）：`{vptr@+0, use_count@+8, weak_count@+0xC}`
- **memory::SharedPtr**（Boost 风格自定义实现）：同样 `{vptr, uses, weaks}` 布局
- 用 `dp <控制块地址>` 或 `db` 读 uses/weaks；**非 0 即仍被持有**

```
dp <控制块地址>
```

### 8. 线程栈排除

```
~*kv
```

（或 `~*k 30` 取深栈）确认无死锁、无排队、无在途写盘 → 数据滞留不是"执行未完成"。

### 9. 运行时对照实验（决胜）

- 断点实测容器 `size()`（排除缓存本体持有，验证 move 是否生效）
- 手动 `join()` 线程池 → 内存回落 = **线程池保留已执行任务对象**（任务捕获未销毁）

## 注意事项

> [!warning] 踩坑点
> `!heap -p -a` 需要 pageheap（gflags）支持，普通 dump 不可用；`s -q` 全范围搜索大 dump 耗时较长，建议限定堆区间；`!heap -stat` 只显示前 20 行，大泄漏需配合 `!heap -flt` 精确枚举。

- 案例应用：[[tnrs-multisensor-jpeg-cache-threadpool-retention]]
