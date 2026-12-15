# L2 条目格式

## 简单项目

一个主题一个 UTF-8 的 `.md` 文件，直接放在 L2 根目录。文件名宜用稳定短名。以下仅是格式示例，用实际结论、出处与日期替换。

```markdown
---
scope: project
type: rule
status: active
source: docs/style.md
updated: 2026-12-15
description: 文档语言约定
---
面向用户的说明使用简体中文。
```

必填五项为 `scope、type、status、source、updated`。建议写一句 `description`，不填 `name` 时用文件名生成标题。`source` 写可核对的路径、提交号或用户决策出处。`updated` 是最后编辑日期，使用 YYYY-MM-DD。

- `scope` 可用 project、global、process:collab 或具体业务域。`type` 取 fact、decision、progress、rule、procedure。
- `active` 为有效。存疑先记 `candidate`，核实后转正，超过 7 天提醒。被取代改 `historical`，误判改 `revoked`。只有有效条目参与默认召回。归档位置与状态分开。
- 解析器只读顶层单行字段、行内简表和缩进的短横线列表。字段名不能重复。勿用行尾注释、多行标量或复杂 YAML。正文与工具自有 metadata 由作者维护。

## 写一条记忆

在目标项目根运行。草稿放在 L2 和权威源目录之外。写已有条目前先读取原文和摘要，编辑期间有冲突须重新核对。

```bash
python .memory/memory-kit/memory.py save language.md
python .memory/memory-kit/memory.py save language.md --input draft.md --expect new --apply
python .memory/memory-kit/memory.py check --quiet
```

新建可省略 `--expect new`。更新使用读取原文时的 SHA-256，也可直接用 `recall --json` 的 sha256 字段，无需另取摘要。省略 `--apply` 只比对摘要和基本字段。写入时同步自动区，检查失败会尝试回滚。若由编辑器直接修改条目，运行 `index --diff`，核准后 `index --apply`，再校验。直接编辑不受锁保护。

## 复杂项目按需增加

| 字段 | 使用条件 |
|---|---|
| id | 跨文件关联或预计改名时设稳定唯一值，默认取文件名去后缀 |
| aliases、tags | 有别名、旧称或常用检索词 |
| related | 相关 ID 列表，召回最多扩展一层 |
| supersedes | 记录替代来源，同时手工更新旧条目状态 |
| created、verified_at | 分别记录创建和实际核实日期。fact、progress 超 30 天提醒，未记录核实日期时以 updated 为参考 |
| revisit_when | 待办、挂起或外部条件变化时写明复核条件 |
| owner | 协作责任人，仅作登记 |

## 索引边界

`MEMORY.md` 是入口。自动区中状态、日期、标题、摘要取自条目，按文件名排序。自动区外保留人工说明，勿再列同名索引行。

```markdown
<!-- MEMORY-AUTO:START -->
- [language](language.md) — 文档语言约定 ｜ 有效 · 2026-12-15
<!-- MEMORY-AUTO:END -->
```

旧手工索引不强制转换，兼容 MM-DD。无成对标记时脚本拒绝重建，手工维护条目和索引后运行校验。转换前保留原件，移出手工说明，只在待生成的行前后加标记并复核差异。`SCHEMA.md`、`YYYY-MM-DD.md`、`archive/` 不进主题索引。
