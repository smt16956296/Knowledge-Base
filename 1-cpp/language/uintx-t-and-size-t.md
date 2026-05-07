---
title: uintx_t 和 size_t
tags: [cpp, language, types, cross-platform]
date: 2026-05-07
---

## uint8_t / uint16_t / uint32_t / uint64_t

这些数据类型中都带有 `_t`，`_t` 表示这些数据类型是通过 `typedef` 定义的，而不是新的数据类型。它们其实是已知的类型的别名。

使用这些类型的原因：方便代码的维护，在涉及到跨平台时，不同的平台会有不同的字长，所以利用预编译和 `typedef` 可以方便的维护代码。

具体定义（各平台有所不同，以实际为准）：

![uintx_t 定义](../../attachments/uintx_t-definition.png)

**特别注意**：`uint8_t` 实际上是一个 `char`，输出 `uint8_t` 类型的变量实际上输出其对应的字符，而不是数值。

```cpp
uint8_t num = 67;
cout << num << endl; // 输出 'C'，'C' 的 ASCII 码为 67
```

## size_t 和 int

`size_t` 是 C/C++ 标准在 `stddef.h` 中定义的。这个类型足以用来表示对象的大小。`size_t` 的真实类型与操作系统有关：

```cpp
// 在 32 位架构中被普遍定义为
typedef unsigned int size_t;     // 4 bytes

// 在 64 位架构中被定义为
typedef unsigned long size_t;    // 8 bytes
```

与 `size_t` 不同，`int` 在不同架构下都是 4 字节；且 `int` 为带符号数，`size_t` 为无符号数。
