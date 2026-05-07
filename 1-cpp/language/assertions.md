---
title: 断言（Assertions）
tags: [cpp, language, debugging, static-assert]
date: 2026-05-07
---

## 断言简述

断言（assertion）是编程中的一种常用手段。在通常情况下，断言就是将一个返回值总是真（或者我们需要是真）的判别式放在语句中，用以排除在设计逻辑上不应该出现的情况。

### 运行时断言

C++ 头文件 `<cassert>` 提供了 `assert` 宏，用于运行时断言：

```cpp
#include <cassert>

double Sub(int dividend, int divisor)
{
    assert(divisor != 0);
    return static_cast<double>(dividend) / static_cast<double>(divisor);
}
```

运行时断言的局限：只能在运行时检查，而且只有执行到相关代码路径时才会触发。

## 静态断言

C++11 引入了 `static_assert`，在编译期进行检查：

```cpp
static_assert(bool_constexpr, message)  // 从 C++11 起
static_assert(bool_constexpr)           // 从 C++17 起（可省略 message）
```

特点：
- 第一个参数必须是**常量表达式**（编译期可计算）
- 如果常量表达式依赖于模板参数，则延迟到模板实例化时再执行
- 编译期断言，**不生成目标代码**，无运行时性能损失

### 适用场景

- 检查模板参数约束
- 检查平台相关常量
- 检查数据结构大小/对齐
- 替代 `BOOST_STATIC_ASSERT`，改善编译信息的可读性

## 选择建议

| 场景 | 使用 |
|------|------|
| 检查编译期可知的条件 | `static_assert` |
| 检查运行时参数 | `assert` |
| 模板参数约束检查 | `static_assert` |
| 指针非空等运行时前置条件 | `assert` |
