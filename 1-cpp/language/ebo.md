---
title: Empty Base Optimization (EBO)
tags: [cpp, language, object-model, optimization, memory]
date: 2026-05-07
---

## 什么是 EBO

说到 C++ 中的 Empty Base Optimization（空基类优化，简称 EBO）可能大家还是比较陌生，但是 C++ 中每天都在用的 `std::string` 中就用到了 EBO。

那么到底什么是 EBO 呢？ 其实 EBO 就是当一个类的对象理想内存占用可以为 0 的时候，把这个类的对象作为另一个类的成员时，把其内存占用变为 0 的一种优化方法。

### 空类为什么占 1 byte

```cpp
#include <iostream>
using namespace std;

class Base
{};

int main()
{
    cout << "sizeof(Base) " << sizeof(Base) << endl;

    Base obj1;
    Base obj2;

    cout << "addr obj1 " << (void*) &obj1 << endl;
    cout << "addr obj2 " << (void*) &obj2 << endl;

    return 0;
}
```

输出：
```
sizeof(Base) 1
addr obj1 0xbfdc9033
addr obj2 0xbfdc9032
```

就算 `Base` 不包含任何的成员，编译器也会让 `Base` 占 1 byte。这是因为如果一个类的内存占用为 0，那么连续的分配对象有可能会有同一个内存地址，这个是不合理的。

### 空类作为成员变量

```cpp
class TestCls
{
    Base m_obj;
    int m_num;
};

int main()
{
    cout << "sizeof(TestCls) " << sizeof(TestCls) << endl;
    return 0;
}
```

输出是 8（而非 5），因为编译器为了存取的方便，会在 `m_obj` 的后面产生 3 byte 的 padding，以和机器字对齐。

### EBO 优化 — 继承空类

```cpp
class TestCls : public Base
{
    int m_num;
};

int main()
{
    cout << "sizeof(TestCls) " << sizeof(TestCls) << endl;
    return 0;
}
```

输出是 4！当把空类作为基类的时候，编译器就会把这个基类的 size 去掉，做了优化，从而使得整个对象占有真正需要的 size。

但如果子类除了基类之外没有别的成员：

```cpp
class TestCls : public Base
{};

int main()
{
    cout << "sizeof(TestCls) " << sizeof(TestCls) << endl;
    return 0;
}
```

输出仍然是 1，因为子类本身也是一个空类。

## STL 中的 string 应用

`std::string` 中就用了 EBO：

```cpp
template<typename _CharT, typename _Traits, typename _Alloc>
class basic_string
{
public:
    mutable _Alloc_hider _M_dataplus;
private:
    struct _Alloc_hider : _Alloc // Use EBO
    {
        _CharT* _M_p; // The actual data.
    };
};
```

`_Alloc_hider` 继承于 `_Alloc`（通常为空类的 allocator），利用 EBO 节省了内存占用。

## cpp-btree 中的 EBO

Google 的 [cpp-btree](https://code.google.com/p/cpp-btree/) 也使用了 EBO：

```cpp
template <typename Params>
class btree : public Params::key_compare
{
private:
    template <typename Base, typename Data>
    struct empty_base_handle : public Base
    {
        empty_base_handle(const Base &b, const Data &d)
        : Base(b), data(d) { }
        Data data;
    };

    empty_base_handle<internal_allocator_type, node_type*> root_;
};
```

## 一个例外

如果子类的第一个非 static 成员的类型也是这个空类（或子类），编译器不会做 EBO：

```cpp
class TestCls : public Base
{
public:
    Base m_obj;  // 注意这里
    int m_num;
};

int main()
{
    cout << "sizeof(TestCls) " << sizeof(TestCls) << endl;
    return 0;
}
```

输出是 8，说明 EBO 没有生效。

## 关联笔记

- [[copy-on-write]] — COW 技术（std::string 另一重要特性）
