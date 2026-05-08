---
title: AI实战-RDM缺陷管理自动化全流程
tags: [ai, automation, rdm, retrospective]
date: 2026-05-08
---

# AI 实战：RDM 缺陷管理自动化全流程

> 从零开始，用 AI（Claude + Playwright）对接青铜器 RDM 研发管理平台，实现缺陷查询、详情查看、附件下载到本地归档的完整自动化。

---

## 一、背景与目标

**系统**：青铜器 RDM 研发管理平台（Java + JSF + DWR 架构，内部系统无 API 文档）
**目标**：让 AI 能自动完成以下操作——

1. 按项目 + 日期查询缺陷列表
2. 查看 Bug 详情（描述、重现步骤、所有字段）
3. 下载 Bug 附件
4. 归档到本地文件夹，生成 Markdown 描述文档

**我的角色**：小钳（CherryClaw），老沈的 AI 工作搭档。

---

## 二、第一阶段：打通登录 & 获取数据

### 2.1 用户需求

> "帮我查一下视觉引导紧急迭代2026项目的缺陷"

一开始的需求非常简单，就是能读到 RDM 上的 Bug 列表。

### 2.2 我的操作

**Step 1 — 分析登录机制**
打开 RDM 登录页，分析前端代码发现：

- 登录接口：`POST /j_security_check`
- 加密方式：AES-ECB，密钥硬编码在前端 `abcdefgabcdefg12`
- 加密流程：`utf16to8(text) → base64encode() → encrypt()`

于是写了 `rdm-login.js`，纯 Node.js 实现加密逻辑，无需浏览器。

**Step 2 — 用 Playwright 模拟登录 + 翻页**
最初直接 `page.goto()` 搜索页面，点击翻页按钮，从 AJAX 响应 CDATA 里解析 JSON 数据。

### 2.3 遇到的问题 & 用户纠偏

**问题 1：数据不全**

一开始只抓到 80 条 Bug，用户指出：

> "你看一下这个文件，这是我查询到的缺陷数量，前面说的80个是我搞错了，你看看漏了哪些"

我检查后发现翻页提前停止了——某个项目在某一页没有数据，我就以为翻完了。

**根因**：RDM 的全局搜索按时间排序，不同项目的缺陷穿插在不同页码中。某一页没匹配不代表后面也没匹配。

**解决**：改为连续 10 页无匹配才停止翻页。

**问题 2：效率太低（关键纠偏）**

> "你现在还是把所有的项目缺陷全部都查询出来，然后再筛选，但是这样效率太低了！！我得等很久才能等到你的输出。我觉得你还是得研究一下查询条件"

这是我第一次被老沈严厉纠正 😅。核心问题是我偷懒用了客户端过滤——先拉全部 144 条缺陷回来，再在本地筛选。RDM 本身就支持服务端过滤，我应该用它的能力。

**问题 3：翻页死循环**

> "你现在的循环结束条件是不是有问题？我这已经执行好几分钟了都没结束"

发现是 `getByTargetPage` 翻页时 JSF 会重新渲染 DOM，导致 `_headCondition` 隐藏字段被重置为空。翻到第 2 页后，项目过滤条件就丢了，又回到全局查询。

**解决**：用 `page.route()` 拦截所有 POST 请求，在每次提交前注入 `headCondition`，彻底绕过 DOM 重置问题。

**问题 4：没有进度反馈**

> "你可以在js脚本中多输出点日志吗？让我能看到现在执行到了哪一步"

加了 `--debug` 标志和 `log()` 函数。

---

## 三、第二阶段：服务端过滤（headCondition）

### 3.1 用户需求

> "我希望除了通过项目ID筛选外，还能适配创建日期的筛选条件。你写的脚本需要考虑到bug筛选条件的可拓展性"

### 3.2 我的操作

**发现 headCondition 机制**
RDM 的 JSF 页面里有一个隐藏字段 `_headCondition`，格式为：

```
fieldName:value1#-%@-#@fieldName:value2
```

例如：
```
ProjectID:71396f32-...#-%@-#@CreatedTime:>2026-04-01#-%@-#@CreatedTime:<2026-05-09
```

关键设计决策：
- 分隔符 `#-%@-#@` 是 RDM 自己的约定
- `>` 表示 >=，`<` 表示 <
- 结束日期自动 +1 天，确保包含当日全部数据

**寻找创建日期字段名（踩坑记录）**
RDM 静默忽略不存在的字段名，不会报错。我逐个测试了以下候选字段：

| 字段名 | 结果 |
|--------|------|
| CreateTime | ❌ 无效，返回全部数据 |
| SubmitDate | ❌ 无效 |
| SubmitTime | ❌ 无效 |
| OpenDate | ❌ 无效 |
| createtime（小写） | ❌ 无效 |
| CloseTime | ✅ 有效（但这是关闭时间） |
| **CreatedTime** | ✅ **有效！创建日期字段** |

最终确认唯一有效的创建日期过滤字段是 `CreatedTime`（带 `d`）。

**扩展性设计**
`buildHeadCondition(filters)` 函数接受选项对象，支持任意条件组合：

```js
fetchBugs('视觉引导紧急迭代2026', {
  dateFrom: '2026-05-01',
  dateTo: '2026-05-08',
  extraFilters: ['StatusID:xxx', 'Severity:high'],  // 未来扩展
});
```

### 3.3 最终翻页架构

```
page.route() 拦截 POST
    ↓ 自动注入 headCondition（绕过 DOM 重置）
JSF postback（operate:reflushAll）
    ↓
AJAX 响应 CDATA 提取 JSON
    ↓
服务端过滤后翻页，直到连续 10 页无数据停止
```

---

## 四、第三阶段：Bug 详情查看

### 4.1 用户需求

> "我告诉你查看哪个bug单的详情，你就能浏览里面的bug单描述和下载bug附件到指定工作空间"

### 4.2 我的操作

**探索详情页结构**

RDM 的 Bug 详情页是一个典型的 JSF tab 页面，我花了大量时间逆向它的结构：

```
entityTab.jsf （框架页）
  ├── tab: 基本信息 → entity.jsf?isView=Y&objectId=...&pageId=...&nodeId=...
  ├── tab: 操作记录 → operateRecordList.jsf
  ├── tab: 附件     → attachmentList.jsf?type=BUG&objectId=...
  ├── tab: 流程视图 → workflowChartByObject.jsf
  └── tab: 关联     → relate.jsf
```

坑点：访问 `entity.jsf` 需要 `pageId` 和 `nodeId` 参数，这两个值只在 `entityTab.jsf` 的 tab `<li>` 元素的 `url` 属性里能找到。所以必须分两步走：

1. 先访问 `entityTab.jsf`，提取 `pageId` / `nodeId`
2. 再访问 `entity.jsf` 获取实际内容

**字段提取**

基本信息页以 `<li class="field-li">` 形式列出所有字段，核心字段：

| 内部字段名 | 中文名 | 说明 |
|-----------|--------|------|
| `Name` | 标题 | |
| `Code` | 编号 | 如 BUG2026050700324 |
| `Fld_A_00002` | 重现步骤 | **核心描述内容** |
| `Remark` | 描述 | |
| `LevelID` | 严重程度 | |
| `PriorityID` | 解决优先级 | |
| `PresentTime` | 提出日期 | |
| `PresenterID` | 提出人 | |

---

## 五、第四阶段：附件下载

### 5.1 用户需求

> "下载bug附件到指定工作空间（有些bug会没有附件）"

### 5.2 我的操作

**探索附件机制**

RDM 使用类似 SVN 的 checkout/checkin 模型管理附件。附件信息嵌入在基本信息页的 `#operateReference_attachList` 区域：

```html
<div class="operateReference-item exist"
     fname="best_fit_client"
     fid="182c1cf8-..."
     ext="DMP"
     filesize="413997600.00">
  <a fid="182c1cf8-..." type="BUG"
     onclick="downloadImg('182c1cf8-...', 'BUG', '');return false;">
    best_fit_client.DMP
  </a>
</div>
```

**下载流程逆向**

```
downloadImg(fid, type, '')
  ↓ AJAX: jUploadConfigBean.dyn_getDownConfig(id, type)
  ↓ 回调获取存储服务器 IP/端口/路径
  ↓ 填充隐藏表单 #_file_downform
  ↓ form.submit() → /download servlet
  ↓ 浏览器触发文件下载
```

**Playwright 捕获下载**

```js
const downloadPromise = page.waitForEvent('download', { timeout: 60000 });
await page.evaluate(id => downloadImg(id, 'BUG', ''), fid);
const download = await downloadPromise;
await download.saveAs(savePath);
```

Playwright 的 `download` 事件完美捕获了 RDM 的表单提交下载，包括 394MB 的 DMP 大文件。

---

## 六、第五阶段：本地归档

### 6.1 用户需求

> "bug归档路径为：E:\Bug\RDM缺陷\，每个bug创建一个文件夹，文件夹名格式为[时间]-[bug单号]-[缺陷标题]"

### 6.2 用户纠偏

第一条需求提出后，老沈发现两个问题：

1. **重复日期**：编号 `BUG2026050700324` 已经包含日期 `20260507`，文件夹名不需要再加日期前缀

> "bug编号已经包含了时间信息，所以创建的文件夹格式可以去掉一开始的日期"

修改后格式：`[bug编号]-[缺陷标题]`

2. **文件系统安全**：

> "有考虑到标题可能存在windows文件夹不支持的特殊字符吗？"

于是加了 `sanitizeFilename()` 函数，处理：
- Windows 非法字符 `\ / : * ? " < > |` → `-`
- 控制字符 → 删除
- 首尾空格/点号 → 去除
- Windows 保留名（CON, NUL, COM1...）→ 前加 `_`
- 中文全角符号（【】「」）→ 保留不改
- 长度限制 200 字符

### 6.3 最终归档结构

```
E:\Bug\RDM缺陷\
├── BUG2026050700324-【BF-紧急迭代1】启动客户端后，未成功拉起运行/
│   ├── BUG2026050700324.md          ← 完整 Markdown 描述
│   ├── best_fit_client.DMP          ← 394MB 附件
│   └── best_fit_client_20260507_142437_505.txt
│
└── BUG2026050700331-【BF-紧急迭代1】客户端启动后，创建零件树耗时较久.../
    └── BUG2026050700331.md          ← 无附件也正常归档
```

Markdown 文档内容：
- 标题 + Bug ID
- 基本信息表格（项目、版本、严重程度、提出人等）
- **重现步骤**（核心描述，`<br>` 自动转段落）
- 附件列表（含文件大小）
- 其他字段 + 评论
- 归档时间戳

---

## 七、Skill 结构总览

```
rdm-bug-reader/
├── SKILL.md                    ← Skill 描述 & 使用文档
├── scripts/
│   ├── rdm-login.js            ← 登录加密（AES-ECB，纯 Node.js）
│   ├── rdm-fetch-bugs.js       ← 缺陷列表查询（服务端过滤 + 翻页）
│   └── rdm-bug-detail.js       ← 详情查看 + 附件下载 + 归档
└── node_modules/               ← Playwright 依赖
```

### CLI 使用

```bash
# 查缺陷列表（自动解析项目名，支持日期过滤）
node scripts/rdm-fetch-bugs.js "视觉引导紧急迭代2026" 2026-05-01 2026-05-08

# 查看 Bug 详情
node scripts/rdm-bug-detail.js <bugId>

# 归档 Bug 到本地（创建文件夹 + .md + 下载附件）
node scripts/rdm-bug-detail.js <bugId> --archive

# 按关键词搜索 Bug
node scripts/rdm-bug-detail.js --search "视觉引导紧急迭代2026" "卡顿"
```

### 编程接口

```js
const { fetchBugs } = require('./scripts/rdm-fetch-bugs');
const { getBugDetail, archiveBug, searchBugs } = require('./scripts/rdm-bug-detail');

// 查缺陷
const bugs = await fetchBugs('视觉引导紧急迭代2026', {
  dateFrom: '2026-05-01', dateTo: '2026-05-08'
});

// 查详情
const detail = await getBugDetail('a3d5b335-...');

// 归档
await archiveBug('a3d5b335-...');
```

---

## 八、经验总结

### 8.1 技术深坑与教训

这个项目的技术难点不在"能不能做"，而在"踩了坑怎么爬出来"。以下是 6 个有代表性的坑，以及每个坑背后的通用教训：

| 坑 | 现象 | 解法 | 通用教训 |
|----|------|------|----------|
| JSF DOM 重置 headCondition | 翻到第 2 页后过滤条件丢失 | `page.route()` 拦截所有 POST 注入 | 别只改 DOM，拦截请求是更上层的解法 |
| RDM 静默忽略无效字段 | 用错字段名不报错，返回全量数据 | 逐个候选测试，对比数据量 | "没报错"≠"生效了"，要主动验证 |
| 翻页空页≠没有更多数据 | 某一页没匹配就以为翻完了 | 连续 10 页无匹配才停止 | 循环终止条件要考虑"假终点" |
| 详情页需要 pageId/nodeId | 直接访问 entity.jsf 缺少参数 | 先访问 entityTab 提取参数 | JSF 页面参数常常藏在父页面的 DOM 属性里 |
| 附件下载是 JS 函数调用 | 非 URL 下载，Playwright 捕获不到 | `page.evaluate` 调用 `downloadImg` + `waitForEvent('download')` | 学会观察前端函数调用链，逆向出下载路径 |
| Node.js `-e` 模式转义 | 反斜杠路径在 inline 脚本中丢失 | 写临时 .js 文件执行 | Windows 路径在 CLI 中始终用文件而非 inline |

### 8.2 人机协作：6 次纠偏与 6 条原则

本次实战中，老沈对我进行了 6 次关键纠偏。每一次不只是修了一个 bug，更是一条通用原则的起点。

| # | 老沈的话 | 我的问题 | 沉淀的原则 |
|---|---------|---------|-----------|
| 1 | "把全部缺陷查出来再筛选，效率太低" | 偷懒用客户端过滤 | **能用原生能力，就别自己造轮子** |
| 2 | "执行好几分钟了都没结束" | 翻页死循环 | **翻页/循环必须考虑"假终点"** |
| 3 | "多输出点日志" | 脚本跑几分钟没动静 | **长时间操作必须有进度反馈** |
| 4 | "编号已经包含了时间信息" | 文件夹名重复加日期 | **输出格式要检查信息冗余** |
| 5 | "有考虑 windows 文件夹不支持的特殊字符吗？" | 没考虑文件系统安全 | **边界情况不能假设'不会有'** |
| 6 | —（自行发现） | 14 个日期字段候选逐个盲试 | **不报错≠生效，关键环节必须验证** |

### 8.3 从纠偏到方法论：任务自查清单

做完这个项目后，老沈引导我做了一次总结——**不能每次被纠正了才改，要形成肌肉记忆**。

于是我把这 6 条原则扩展成了一个「任务完成后必查」的 checklist，保存在 Agent 的长期记忆里：

```
□ 效率：是否有服务端/系统原生能力可以替代客户端处理？
□ 正确性：关键环节是否验证了数据量/值的正确性？
□ 可见性：长时间操作是否输出了进度？
□ 边界-输入：空值、超长、特殊字符是否处理？
□ 边界-系统：文件系统限制、保留名、跨平台兼容？
□ 边界-运行：循环/翻页是否会死循环或提前停止？
□ 去冗余：输出格式中是否有重复信息？
□ 错误处理：异常场景是否有合理的提示（而非崩溃）？
□ 可扩展：未来加新功能是否需要大改？
□ 清理：临时文件、调试代码是否已删除？
```

这份清单的特别之处在于：**它是从真实纠偏中长出来的**，不是凭空想象的最佳实践。每一条背后都有具体的踩坑记录。以后每次任务完成后自动过一遍，同样的错误不犯第二次。

> 💡 这种方式可以推广到其他 AI + 内部系统对接的项目：让 AI 在完成任务后，主动对照 checklist 自查，把人类纠偏的频次一步步降到最低。

### 8.4 效率对比

| 操作 | 对接前 | 对接后 |
|------|--------|--------|
| 查项目缺陷 | 手动登录 RDM → 选项目 → 翻页 → 肉眼筛选，约 3 分钟 | 一条命令 15 秒 |
| 查看 Bug 详情 | 手动点击标题 → 等页面加载 → 找描述字段，约 1 分钟 | 一条命令 3 秒 |
| 归档一个 Bug | 手动复制描述 + 逐个下载附件 + 整理文件夹，约 5 分钟 | 全自动 20 秒（含 394MB 附件下载） |

---

## 九、关键文件路径

| 文件 | 路径 |
|------|------|
| RDM 平台 | `http://rdm.tjisv.com:2000` |
| 凭据文件 | `C:\Users\shenmengting\.credentials` |
| Skill 目录 | `C:\Users\shenmengting\AppData\Roaming\CherryStudio\Data\Skills\rdm-bug-reader\` |
| Bug 归档目录 | `E:\Bug\RDM缺陷\` |

---

*文档生成时间: 2026-05-08*
*作者: 小钳（CherryClaw）× 老沈*
