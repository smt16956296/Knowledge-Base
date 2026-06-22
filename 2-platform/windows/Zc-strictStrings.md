---
title: Zc:strictStrings — MSVC 编译器选项
tags: [windows, msvc, compiler, msvc-compatibility]
date: 2026-02-05
---

# /Zc:strictStrings — MSVC 编译器选项

## 一句话

禁止将字符串字面量（string literal）隐式转换为 `char*` / `wchar_t*`，强制要求 `const` 限定。

## 语法

```
/Zc:strictStrings      # 启用：要求 const 限定
/Zc:strictStrings-     # 禁用：允许隐式转换（默认）
```

## 背景：C++ 标准怎么说

C++ 中字符串字面量的类型是 **`const char[N]`** 或 **`const wchar_t[N]`**，它是不可变的。但历史上 MSVC 为了兼容旧代码，默认允许：

```cpp
char* str = "hello";   // C++ 标准禁止，MSVC 默认放行
str[2] = 'a';          // 运行时崩溃：access violation
```

C++11 起明确禁止这种隐式转换（丢掉 const 限定），C++17 同样维持。

## 行为对照

```cpp
// --- 不加 /Zc:strictStrings（默认）---
char* str = "hello";       // 编译通过，无警告
str[2] = 'x';              // 运行时崩溃: access violation

// --- 加了 /Zc:strictStrings ---
char* str = "hello";       // ❌ 编译错误: error C2440
                            // Conversion from string literal loses const qualifier
const char* str = "hello"; // ✅ 必须加 const
```

**`auto` 自动正确**：

```cpp
auto p = "hello";    // p 的类型是 const char*，自动带上 const
p[0] = 'H';          // 编译错误，安全
```

## 各版本默认行为

| VS 版本 | 单独 /Zc:strictStrings | /permissive- 下 |
|---------|------------------------|-----------------|
| VS2013 | 默认关闭，手动启用 | /permissive- 不存在 |
| VS2015 | 默认关闭，手动启用 | 自动开启 |
| VS2017+ | 默认关闭，手动启用 | **自动开启** |

> `/permissive-` 选项会自动开启 `/Zc:strictStrings`、`/Zc:referenceBinding`、`/Zc:rvalueCast`。
> 如果 `/permissive-` 导致某些老代码或第三方头文件编译失败，可以用 `/Zc:strictStrings-` 单独关掉。

## 实际场景

### 场景 1：老代码报一堆 C2440

老项目中大量 `char*` 接字符串字面量：

```
error C2440: 'initializing': cannot convert from 'const char [6]' to 'char *'
message: Conversion from string literal loses const qualifier (see /Zc:strictStrings)
```

**有几种处理方式**：

| 方式 | 适用场景 |
|------|---------|
| 逐个加 `const` | 代码量不大，愿意改 |
| 加 `/Zc:strictStrings-` | 第三方头文件（如 `omscript.h`），改不动 |
| 关 `/permissive-` | 整个项目都不想走严格模式 |

### 场景 2：接口函数签名不匹配

```cpp
void log(char* msg);           // 旧签名
log("error occurred");         // /Zc:strictStrings 下报错

// 修复
void log(const char* msg);     // 改签名为 const
```

### 场景 3：BSTR 相关（Windows COM）

```cpp
// omscript.h 典型问题
BSTR b = L"hello";  // BSTR 即 wchar_t*，C++11 起转换非法
// 解决方案：编译该文件时加 /Zc:strictStrings-
```

## VS 中如何设置

1. 项目属性 → **C/C++** → **命令行**
2. **其他选项** 中填入 `/Zc:strictStrings`（或 `/Zc:strictStrings-` 关闭）

或者用 MSBuild：

```xml
<AdditionalOptions>/Zc:strictStrings %(AdditionalOptions)</AdditionalOptions>
```

## 与其他 /Zc 选项的关系

| 选项 | 功能 |
|------|------|
| `/Zc:strictStrings` | 字符串字面量 const 限定 |
| `/Zc:referenceBinding` | 禁止临时量绑定到非 const 左值引用 |
| `/Zc:rvalueCast` | 右值引用转换规则严格执行 |
| `/Zc:__cplusplus` | `__cplusplus` 宏值正确反映标准版本 |
| `/permissive-` | **一键开启以上所有** |

## 建议

- **新项目**：直接开 `/permissive-`，一劳永逸
- **老项目**：逐步推进，先对核心模块开 `/Zc:strictStrings`，第三方依赖用 `-` 放行
- **修复原则**：优先改代码加 `const`，而不是关选项

## 参考资料

- [Microsoft Learn: /Zc:strictStrings](https://learn.microsoft.com/en-us/cpp/build/reference/zc-strictstrings-disable-string-literal-type-conversion?view=msvc-170)
- [Microsoft Learn: /Zc (Conformance)](https://learn.microsoft.com/en-us/cpp/build/reference/zc-conformance?view=msvc-170)
- [Microsoft Learn: /permissive-](https://learn.microsoft.com/en-us/cpp/build/reference/permissive-standards-conformance?view=msvc-170)
