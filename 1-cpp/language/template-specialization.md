---
title: 全特化与偏特化
tags: [cpp, language, template, specialization]
date: 2026-05-07
---

## 全特化

全特化一般用于处理有特殊要求的**类或者函数**，此时的泛型模板无法处理这种情况。

### 类的全特化

```cpp
#include <iostream>
#include <cstring>
using namespace std;

template<typename T>
class A {
  public:
    bool cmp(const T &t1, const T &t2) {
        return t1 == t2;
    }
};

template<>
class A<char*> {   // 全特化，仍然需要 template<> 声明
  public:
    bool cmp(const char* t1, const char* t2) {
        while(*t1 != '\0' && *t2 != '\0') {
            if(*t1 != *t2) return false;
            ++t1; ++t2;
        }
        return true;
    }
};

int main() {
    A<int> cmp;
    cout << cmp.cmp(1, 2) << endl;          // 0
    char* c1 = "hello", *c2 = "hello";
    A<char*> cmp1;
    cout << cmp1.cmp(c1, c2) << endl;       // 1
    return 0;
}
```

上述是一个比较类，但 `==` 比较的是 C 风格字符串的首地址，而我们需要比较内容，所以进行全特化。

### 函数的全特化

```cpp
template<typename T1, typename T2>
bool cmp(T1 &t1, T2 &t2) {
    return t1 == t2;
}

template<>
bool cmp(char* &p1, char* &p2) {
    auto pt1 = p1, pt2 = p2;
    while(*pt1 != '\0' && *pt2 != '\0') {
        if(*pt1 != *pt2) return false;
        ++pt1; ++pt2;
    }
    return true;
}
```

## 偏特化

如果只想特别指定部分的类型，需要进行偏特化：

```cpp
template<typename T, typename T1>
class A {
  public:
    A() = default;
    A(const T1& n) { cout << n << endl; }
    bool cmp(const T &t1, const T &t2) {
        return t1 == t2;
    }
};

template<typename T1>  // 偏特化
class A<char*, T1> {
  public:
    A() = default;
    A(T1& n) { cout << n << endl; }
    bool cmp(const char* t1, const char* t2) {
        while(*t1 != '\0' && *t2 != '\0') {
            if(*t1 != *t2) return false;
            ++t1; ++t2;
        }
        return true;
    }
};
```

### 函数模板没有偏特化

因为函数重载的概念，C++ 根据参数类型判断重载哪一个函数，如果再引入偏特化会与之冲突。但可以通过 **对模板进行重载** 来实现偏特化的效果：

```cpp
template <typename T>
class C {...};      // 泛化版本，T 可以是任何类型

template <typename T>
class C<T*> {...};  // 特化版本，T 为指针类型
```

## 参考资料

- [https://harttle.land/2015/10/03/cpp-template.html](https://harttle.land/2015/10/03/cpp-template.html)
