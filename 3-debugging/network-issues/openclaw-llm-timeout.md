---
title: OpenClaw LLM 超时问题排查
tags: [network, debug, solved, openclaw, api]
date: 2026-05-07
---

## 问题现象

- 使用 OpenClaw 作为 AI Agent 工具，调用 DeepSeek API 时频繁出现 LLM 超时
- 表现为对话无响应，长时间等待后超时报错
- 环境：Windows 10 · OpenClaw · DeepSeek V4 Flash

## 排查过程

### 1. 检查 OpenClaw 网络连接

```powershell
tasklist | findstr /i "openclaw"
# → openclaw.exe  PID 28040

netstat -ano | findstr "28040"
```

结果：

| 类型 | 连接 |
|------|------|
| 本地监听 | `127.0.0.1:18790`（WebChat / Gateway） |
| 本地监听 | `127.0.0.1:18792` |
| 本地监听 | `127.0.0.1:18793` |
| **唯一外连** | `172.17.17.43:58208 → 183.131.191.171:443` |

关键发现：OpenClaw 没有走公司代理（`172.17.102.8`），而是直连外网。

### 2. 确认远端 IP 身份

```powershell
curl.exe -k -v https://183.131.191.171
```

返回 `Server: TencentEdgeOne` → **腾讯云 EdgeOne CDN**，DeepSeek API 前端加速节点。

### 3. DNS 解析链路

```powershell
nslookup api.deepseek.com
```

```
api.deepseek.com.eo.dnse1.com
  ├→ 183.131.191.171  （腾讯云 EdgeOne CDN）
  └→ 218.92.141.107   （备用节点）
```

数据流：`OpenClaw → 腾讯云 EdgeOne CDN → DeepSeek API`，直连、不走代理。

### 4. 初步怀疑：保密软件数据包限制（后被推翻）

最初怀疑 IT 保密软件对数据包大小做了限制（超过 200KB 丢弃）。OpenClaw 配置中 `contextWindow` 设为 1,000,000（1M tokens），对话增长后 HTTP 请求体可能超限。

临时下调了配置：

```json
{
    "contextWindow": 144000,
    "maxTokens": 8192
}
```

但问题并未根除，说明 200KB 限制不是真正原因。

### 5. 抓包分析（决定性证据）

在 `E:\Bug\20260506_API超时测试\test2.pcapng` 抓包，过滤条件：

```
host 183.131.191.171 || host 218.92.141.107
```

抓包发现：**OpenClaw 成功收到了 DeepSeek API 的 HTTP 响应，但收到后没有将结果回传给 WebChat**。

![[openclaw-llm-timeout-wireshark.png]]

## 根因分析

**OpenClaw 自身 Bug**：收到 API 响应后没有回复消息。

具体流程：WebChat 通过 `127.0.0.1:18790` 发起请求 → OpenClaw 转发给 DeepSeek API → DeepSeek 正常返回响应 → **OpenClaw 收到响应后没有将结果回传给 WebChat** → 用户侧长时间等待后超时。

⚠️ 之前怀疑的「保密软件 200KB 限制」是错误推断——问题在应用层，不在网络层。

## 解决方案

**更换其他 AI Agent 工具**，不再使用 OpenClaw。

之前的 `contextWindow` / `maxTokens` 临时下调也可以恢复，那只是掩耳盗铃。

## 教训/预防

1. **网络层正常 ≠ 应用层正常**：TCP 连接、TLS 握手、HTTP 响应返回都只能说明网络通路 OK，不能排除应用层 Bug
2. **抓包是区分网络问题 vs 应用问题的利器**：Wireshark 能看到完整请求-响应流，响应已返回但客户端没反应 → 问题在客户端
3. **不要在证据不足时下结论**：第一次归因于「保密软件 200KB 限制」只是猜测，没有实锤丢包证据；后续抓包才揭示真正原因
4. **contextWindow vs maxTokens**：前者是历史对话容量（杯子大小），后者是单次回复上限（倒出来的水量），二者独立
