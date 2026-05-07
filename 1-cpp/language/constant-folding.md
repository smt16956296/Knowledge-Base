---
title: 常量折叠（Constant Folding）
tags: [cpp, language, compiler, optimization]
date: 2026-05-07
---

## 定义

常量折叠（Constant Folding）指的是在**编译阶段**，对该变量进行值替换。同时，该常量拥有自己的内存空间，并非像宏定义一样不分配空间。

## 常量折叠 vs 宏

```cpp
#define PI 3.14
int main()
{
    const int r = 10;
    int p = PI;         // 预编译阶段产生宏替换，PI 直接替换为 3.14
    int len = 2 * r;    // 常量折叠，对常量 r 的引用会替换成其对应的值
    return 0;
}
```

两者的区别：
- **宏**：预编译完宏替换完成后，宏名字消失，所有引用已被替换为对应的值，编译器不再维护这个符号
- **常量折叠**：对常量的引用全部替换为常量的值，但**常量名不会消失**，编译器会将其放入符号表中，同时会为其分配空间（栈或全局）

## 常量引用实验

```cpp
int main()
{
    const int i = 0;
    int* j = (int*) &i; // i 有自己的内存空间（否则无法取地址）
    *j = 1;             // 修改 j 指向的内存

    printf("&i: %016llX\t i: %d\n", &i, i);
    printf(" j: %016llX\t*j: %d\n", j, *j);

    return 0;
}
```

输出：
```
&i: 0000006D07AFF7B4     i: 0
 j: 0000006D07AFF7B4    *j: 1
```

说明两点：
1. `i` 和 `j` 指向同一块空间 —— 常量确实有自己的空间
2. `*j = 1` 修改了内存，但 `i` 仍然等于 0 —— 因为编译阶段对 `i` 的引用已被替换为字面值 `0`

## 变量引用 vs 常量引用（反汇编对比）

```cpp
int main()
{
    const int ck = 9;   // 常量
    int ik = ck;

    int i1 = 5;
    int i2 = i1;        // 变量

    return 0;
}
```

反汇编：
```asm
; 常量 ck 的引用
    mov         dword ptr [ck],9      ; ck = 9
    mov         dword ptr [ik],9      ; 直接替换为字面值 9，不访问 ck 的内存

; 变量 i1 的引用
    mov         dword ptr [i1],5      ; i1 = 5
    mov         eax,dword ptr [i1]    ; 先读 i1 到寄存器
    mov         dword ptr [i2],eax    ; 再写入 i2
```

**结论**：常量的使用在编译期被折叠（直接替换为值），而变量的使用需要访问内存。
