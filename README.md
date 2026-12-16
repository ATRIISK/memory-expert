# Memory Expert

**让 Claude Code、Codex、WorkBuddy 共用一份项目记忆。**

[![CI](https://github.com/ATRIISK/memory-expert/actions/workflows/ci.yml/badge.svg)](https://github.com/ATRIISK/memory-expert/actions/workflows/ci.yml)
![Python 3.8+](https://img.shields.io/badge/Python-3.8%2B-3776AB)
[![MIT License](https://img.shields.io/badge/license-MIT-green)](LICENSE)

[跑个示例](#跑个示例) · [接入项目](#接入项目) · [使用指南](#使用指南) · [English](#english-quick-start) · [更新日志](CHANGELOG.md)

昨天和 Claude Code 定好了包裹重量统一用克存储。今天换 Codex 写运费计算，它怎么知道这个约定？如果后来改了单位，它又怎么知道哪条还有效？

Memory Expert 把确认过的决定写进项目里的 Markdown 文件。下一个助手先读索引，再按任务查找仍然有效的条目，沿着出处核对原始约定。

- **换工具也能接着做**。多个助手读同一个 `.memory/` 目录，你也可以直接打开文件审阅。
- **旧决定可以留档**。被替代或撤销的条目退出默认检索，需要追溯时仍能查到。
- **写入前发现冲突**。更新时用原文摘要比对版本。如果别人已经改过，工具会拒绝覆盖。

只需 Python 3.8+ 和标准库。记忆的保存、检索和校验都在本地完成，无需启动服务或调用模型 API。

## 跑个示例

```bash
git clone https://github.com/ATRIISK/memory-expert.git
cd memory-expert
python -B examples/demo.py
```

[示例脚本](examples/demo.py) 在临时目录里保存一条包含 `parcel` 的决定，再用同义词 `package` 查找。运行结束后，临时项目会自动清理。

```text
Store parcel weights in grams.
ERROR=0 WARN=0 INFO=1 [strict]
```

第一行是找回的原文，第二行是严格校验结果。`package` 能命中 `parcel`，是因为示例显式配置了这组同义词。

## 接入项目

### 1. 创建项目记忆

假设你的项目和刚克隆的 `memory-expert/` 在同一父目录。**切换到你的项目根目录**，运行一次初始化命令。已有 `.memory/memory-kit/` 的项目直接从第 2 步开始。

```bash
python -B ../memory-expert/scripts/memory.py init --l2 .memory
```

初始化后，`.memory/MEMORY.md` 是索引，`.memory/memory-kit/` 存放项目自带的脚本和配置。之后的命令都在你的项目根目录执行。

### 2. 让助手接手

支持 Agent Skills 的工具可以将本仓库放在其技能目录下，目录名为 `memory-expert`，入口是 [SKILL.md](SKILL.md)。也可以直接给助手这段指令。

> 开始前先读 .memory/MEMORY.md，按本次任务查找相关规则和有效决定。涉及代码或测试状态时，用当前仓库核实。结束时列出值得保留的新结论和出处，等我确认后再写入并校验。

换一个助手时，让它在同一项目里按这段指令读取即可。Memory Expert 不会自动收集聊天记录。

### 3. 保存第一条决定

在项目根目录新建 UTF-8 文件 `draft.md`。下面沿用包裹示例，实际使用时请替换为项目中已确认的内容、出处和日期。

```markdown
---
scope: project
type: decision
status: active
source: design/units.md
updated: 2026-12-15
description: 包裹重量的存储单位
---
包裹重量统一以克存储。
```

```bash
python -B .memory/memory-kit/memory.py save units.md --input draft.md --expect new --apply
python -B .memory/memory-kit/memory.py recall 包裹重量 --json
python -B .memory/memory-kit/memory.py check --strict --quiet
```

`save` 创建 `.memory/units.md` 并同步索引。`--expect new` 要求目标文件尚不存在。修改已有决定时，先读原文，用 `recall --json` 返回的 `sha256` 替换 `new`。去掉 `--apply` 可以先预览。

## 使用指南

| 你想做什么 | 从哪里开始 |
| --- | --- |
| 查看索引里的全部条目 | `recall --list` 包含各状态的索引行 |
| 查当前约定，或追溯旧决定 | `recall 包裹重量 --rules --explain` 优先保留规则并解释匹配，加 `--history` 可追溯历史和撤销项 |
| 手动编辑后同步索引 | 先用 `index --diff` 核对，再用 `index --apply` 更新自动区。见[条目格式](references/schema.md) |
| 让多个助手分工读写 | 见[协作与归档](references/playbook.md)，按需指定谁负责写入、谁只读 |
| 接手已有项目、配置会话提醒或恢复丢失的条目 | 先运行 `detect` 和 `check --strict --check-only`，见[接手与恢复](references/handoff.md) |

表中的子命令都接在 `python -B .memory/memory-kit/memory.py` 后面。每个子命令都支持 `--help`。

<details>
<summary>项目里有多种叫法，怎么让它们互相匹配？</summary>

在 `.memory/memory-kit/memory_paths.json` 顶层加入 `synonyms` 字段，保留已有配置。

```json
{
  "synonyms": [["包裹", "parcel", "package"], ["库存预留", "存货锁定"]]
}
```

同组词双向匹配，只扩展一层。查询词需要完整匹配组内某一项，英文忽略大小写。普通检索支持子串和中文片段匹配。

</details>

<details>
<summary>条目多了，如何加快检索？</summary>

默认直接扫描文件。加上 `--cache` 后，工具可以用 SQLite FTS5 筛选候选，再回读 Markdown 核对。短查询、历史查询或缓存不可用时会回退到扫描。

```bash
python -B .memory/memory-kit/memory.py recall 包裹重量 --cache --explain
```

如果外部工具改写文件却保留了大小和时间等元数据，去掉 `--cache` 直接核对。想比较两种方式，可在源码仓库运行 [检索基准](benchmarks/recall.py)。

</details>

**公开仓库前请检查记忆内容**。不要写入口令、令牌或私密测试数据。敏感值检查只能提供线索。请将私有条目和 `.memory/memory-kit/.local/` 下的缓存排除在公开提交之外。

## English quick start

Memory Expert lets coding agents share project decisions through local Markdown files. Each entry records its source and status. Search returns active, indexed entries by default. Python 3.8+ is the only requirement.

From the repository root, run the [offline demo](examples/demo.py). It saves a decision in a temporary project, retrieves it using a configured synonym, and checks the index.

```bash
python -B examples/demo.py
```

To use it in your own project, open the project root. The commands below assume the cloned repository is a sibling directory. Skip initialization if the project already has a memory kit.

```bash
python -B ../memory-expert/scripts/memory.py init --l2 .memory
python -B .memory/memory-kit/memory.py detect
python -B .memory/memory-kit/memory.py recall --list
```

Create a UTF-8 `draft.md` outside `.memory/` using the [example entry](#3-保存第一条决定). Replace the source, date, and decision with your own.

```bash
python -B .memory/memory-kit/memory.py save units.md --input draft.md --expect new --apply
python -B .memory/memory-kit/memory.py recall units --json
python -B .memory/memory-kit/memory.py check --strict --quiet
```

For updates, replace `new` with the `sha256` returned by recall to prevent stale writes. Keep private notes and local caches out of public repositories.

[MIT License](LICENSE)
