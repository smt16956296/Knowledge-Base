---
title: delete-later-and-nullptr
tags: [qt, cpp, memory-management]
date: 2026-06-04
---

## 概念/定义

`delete p` 只释放指针指向的内存，不改变 `p` 本身的值。`p` 仍指向原地址，成为**野指针**。`p->deleteLater()` 同样不会修改外部指针变量。

## 关键要点

### 1. delete 后必须置 nullptr

- `delete p` 后，`p` 仍持有原地址，编译器可能将这块内存分配给后续 `new`
- 两个指针指向同一块内存时，通过旧指针写入会意外破坏新数据
- `delete nullptr` 是安全的（C++98 起即保证）

### 2. deleteLater() 后同样要置 nullptr

```cpp
if (m_udpsocket) {
    m_udpsocket->deleteLater();
    m_udpsocket = nullptr;  // 安全且必要
}
```

**原理**：`deleteLater()` 内部将对象的 `this` 地址**已经捕获并投递**到事件队列中。外部指针变量置 `nullptr` 不影响队列中已投递的地址，对象最终仍会被正确删除。

### 3. C++ 标准保证

`delete` 空指针安全从 **C++98** 起就写入标准（`[expr.delete]`）：

> If the value of the operand of the delete-expression is a null pointer value, no destructors are called, and the deallocation function may or may not be called (unspecified), but default deallocation functions are guaranteed to do nothing for null pointers.

C++11/14/17/20 持续维持此保证。

## 示例代码

```cpp
// 反例：不置空导致的问题
int *p = new int(3);
delete p;              // p 仍指向已释放的内存
long *p1 = new long;   // 可能复用 p 释放的内存
*p = 23;               // 通过野指针写入，意外破坏 *p1 的值！

// 正例
int *p = new int(3);
delete p;
p = nullptr;
// 之后 delete p 安全无操作

// Qt 场景
QUdpSocket *socket = new QUdpSocket(this);
socket->deleteLater();
socket = nullptr;      // 安全，不影响事件循环中的删除
```

## 注意事项/踩坑点

- **不要**通过信号槽 disconnect 信号来 `deleteLater` 后置空，槽函数调用顺序不固定
- 判断指针有效性前先检查 `if (ptr)` 或 `if (ptr != nullptr)`
- Qt 对象的 `deleteLater()` 在**事件循环下一次处理**时才真正 delete，期间对象仍存活

## 参考资料

- [delete指针以后应赋值为NULL——QT deletelater指针以后也同样要马上赋值为NULL](https://www.cnblogs.com/liushui-sky/p/5852090.html)
- [cppreference: delete expression](https://en.cppreference.com/cpp/language/delete)
- [C++ standard: [expr.delete]](https://timsong-cpp.github.io/cppwp/expr.delete)
