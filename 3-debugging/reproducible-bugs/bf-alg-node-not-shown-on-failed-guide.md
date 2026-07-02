---
title: BF引导失败时查询界面算法节点不显示
tags: [bf, debug, solved, data-query, ui]
date: 2026-06-29
---

## 问题现象

> [!bug] 现象描述
> 现场操作人员在数据查询页面中，能看到引导记录的时间节点，但点开时间节点后看不到下方的算法节点（"Guide-A01粗定位1"等），因此无法点击查看失败原因。

## 排查过程

### 第一步：日志分析

从现场发回的日志（2.3.4.release.93）发现：

- 下午日志有 19 个 ERROR，全部为 `AutoGuideFlow::checkFeatureLocateResult - all feature locate failed`
- 全部 16 次引导记录都有错误码（`errorCode=7` 特征定位失败 / `errorCode=9` 算法错误）
- 但引导结果 JSON 文件已正常保存到磁盘

### 第二步：服务端代码分析

追踪 `onMeasureStop` → `measureStopProcess` → `measureStopPostProcess` → `NTF_AUTO_GUIDE_RESULT` → `LocalStorageMgr::onGuideResult` → **文件保存 + 数据库写入**

引导失败时，`measureStopProcess` 中 `checkFeatureLocateResult()` 检测到特征定位失败后提前 `return`，但 `onMeasureStop` 并未检查该返回值，继续执行 `measureStopPostProcess()` 发送通知。因此：

- ✅ 引导结果 JSON 文件保存成功
- ✅ MySQL 数据库插入成功（日志无错误）
- ✅ 数据库查询逻辑默认返回所有记录

**结论：服务端行为正常，数据已存储。**

### 第三步：客户端代码定位

在 `data_query_page.cpp::createGuideResultTree` 中找到算法节点创建逻辑：

```cpp
case BUSS_FLOW_ALG_GUIDE:
{
    if (ui->checkBox_guide->isChecked() && (
        iterResult.sinPointGuideResults.size() > 0 ||
        iterResult.bf321GuideResults.size() > 0 || 
        iterResult.rf321GuideResults.size() > 0 ||
        iterResult.gapFlushGuideResults.size() > 0 || 
        iterResult.axisPointGuideResults.size() > 0 ||
        iterResult.bf321AxisGuideResults.size() > 0 ||
        iterResult.rf321AxisGuideResults.size() > 0))
    {
        // 创建算法节点
    }
    break;
}
```

> [!danger] 根因
> 算法节点的创建条件要求 **7个引导结果列表中至少有一个非空**。引导失败时所有结果列表均为空，节点被直接跳过不创建。
> 
> 同理 `BUSS_FLOW_ALG_EVALUATE` 要求 `evaluateResults.size() > 0`，失败时也为空，评价节点同样不显示。

### 第四步：版本追溯

| 版本 | 状态 | 说明 |
|------|------|------|
| 2.3.4.release.93 (r95147, 2025-01-17) | ❌ 有 bug | 旧 `data_query_page.cpp`，节点创建需结果非空 |
| **≥ BF2.3.5** (r98264, 2025-03-27) | ✅ 已修复 | 文件重构为 `guide_data_query_page.cpp`，节点无条件创建 |

r98264 删除了旧 `data_query_page.cpp`，新增 `guide_data_query_page.cpp`。重构后 GUIDE 节点和 EVALUATE 节点均**不再检查结果数据是否为空**，只要复选框选中就创建。

## 解决方案

> [!success] 修复方式
> 去掉节点创建条件中"结果数据非空"的限制，改为只要算法配置存在且复选框选中就创建节点。节点创建后，展示层基于 `errorCode` 和 `errors` 字段显示失败信息。

```cpp
// 修复前：需要结果非空
if (checkbox->isChecked() && (list1.size() > 0 || list2.size() > 0 || ...))
{
    // 创建节点
}

// 修复后：无条件创建（复选框选中即可）
if (checkbox->isChecked())
{
    // 创建节点
    // 子节点/详情由展示层根据 errorCode 处理
}
```

## 经验教训

### 软件设计

1. **数据层与展示层分离不彻底。** 节点创建逻辑混合了"该算法是否存在"和"该算法是否有结果"两个职责。前者应由业务流配置决定，后者影响的是节点下的详情展示，不应作为节点是否存在的判断依据。

2. **状态可见性原则。** 一个系统状态（无论是成功还是失败）都应在 UI 中可见。失败结果不应"隐身"，否则用户无法感知问题、无法排查。引导失败也是一个有价值的"结果"，应当和成功结果一样有完整的展示路径。

3. **条件判断的兜底。** 类似 `size() > 0` 的判断天然排除了空结果场景，当出现错误码但无结果数据时，这个条件的真值反转恰好导致了 bug 的隐藏。这类"非空即有效"的隐含假设需要被显式审查。

### 编码

4. **分支覆盖不足。** 7 个结果列表的 OR 组合条件意味着**只要有一个有数据**就能创建节点——这个条件暗示开发者假设"至少会有一个列表非空"。但失败场景下恰好所有列表都为空，这个假设崩塌。代码中隐含的假设应当显式化或用注释标注。

5. **失败路径的 UI 测试缺失。** 该 bug 存在时间长、影响范围广，说明从 2.3.4 发布到客户现场反馈之间存在测试盲区：测试用例很可能只覆盖了"引导成功 → 查看详情"的 happy path，没有覆盖"引导失败 → 查看错误原因"的 failure path。

6. **重构时遗漏旧版本同步。** BF2.3.5 重构了查询页面，新代码已修复此问题。但旧版本（2.3.4.release.93 等）没有做 cherry-pick 或 backport，导致问题在已发布的 release 版本中存在。

### 测试

7. **异常场景的端到端测试。** 此类 bug 最容易在端到端测试中捕获：模拟引导失败 → 打开查询页面 → 点击记录 → 验证算法节点显示 + 错误信息正确。单元测试不容易发现，因为它是 UI 层展示逻辑的问题。

8. **数据驱动测试。** 构造多组引导结果数据（成功/部分成功/全部失败/不同错误码），验证树形控件在不同数据组合下的表现是否符合预期。

## 关联笔记

- [[bf-log-analyzer]] — 日志分析 skill
- [[bf-debug]] — BF 项目缺陷排查 skill
