# Memory Expert

Portable project memory for AI coding agents. Markdown, Python 3.8+ and the standard library. No server, database or model API required.

[![CI](https://github.com/ATRIISK/memory-expert/actions/workflows/ci.yml/badge.svg)](https://github.com/ATRIISK/memory-expert/actions/workflows/ci.yml) · [Changelog](CHANGELOG.md) · [中文指南](#选一种用法)

## English quick start

Keep decisions in a shared project folder so another agent can pick them up. Search returns current, indexed entries by default. An optional local SQLite FTS5 filter narrows candidates before the Markdown is checked. There are no embeddings or remote calls.

From the repository root, try a complete save and recall in a temporary shipping project. The [example](examples/demo.py) defines two synonyms, retrieves the saved decision and checks the index.

~~~sh
python -B examples/demo.py
python -B scripts/memory.py --version
~~~

In your own project, replace /path/to/skill with the installed skill directory. Save a UTF-8 Markdown file with the five required fields shown in the example. Keep drafts outside .memory.

~~~sh
python -B /path/to/skill/scripts/memory.py init --l2 .memory
python -B .memory/memory-kit/memory.py save units.md --input draft.md --apply
python -B .memory/memory-kit/memory.py recall grams --json
python -B .memory/memory-kit/memory.py check --strict --quiet
~~~

For updates pass the sha256 returned by recall as --expect. The CLI rejects stale writes. Keep the Markdown and trusted baseline together when moving projects. Exclude local caches and private notes from public repositories.

给 Claude Code、Codex、WorkBuddy 等工具共用的项目记忆技能。用 Markdown 保存可核实的结论，用脚本处理检索、索引和资产校验。默认离线运行。

## 选一种用法

| 场景 | 日常维护 | 需要时再读 |
|---|---|---|
| 简单项目，单人或单工具 | 一个索引，每个主题一份条目。少量记忆直接按索引阅读 | [最小条目与更新示例](references/schema.md) |
| 复杂项目，跨工具、多人或长期变更 | 同一个共享索引。按需连接权威文档、指针、台账与归档 | [协作与归档](references/playbook.md) |
| 已有项目、迁移或异常 | 先只读检测、比对，保留手工内容与定制脚本 | [接手与恢复](references/handoff.md) |

## 快速使用

将技能目录安装到工具的 skills/memory-expert，或直接运行仓库脚本。AI 的入口为 [SKILL.md](SKILL.md)。在目标项目根目录执行，`<skill>` 替换为技能所在路径。

```bash
python -B <skill>/scripts/memory.py init --l2 .memory
python -B .memory/memory-kit/memory.py detect
python -B .memory/memory-kit/memory.py check --quiet
```

简单项目初始只有 `.memory/MEMORY.md` 和自带工具的 `memory-kit/`。不会创建示例业务记忆。按 [条目示例](references/schema.md) 写入首条记忆后即可检索。已有项目仅需读取时跳过 init。

```bash
python -B .memory/memory-kit/memory.py recall --list
python -B .memory/memory-kit/memory.py recall 商品导入 --scope shop --rules --explain
python -B .memory/memory-kit/memory.py recall 商品导入 --budget 1500 --json
python -B .memory/memory-kit/memory.py check --strict --check-only
```

## 命令速查

| 子命令 | 用途 |
|---|---|
| detect | 确认当前项目。外部配置用 `--paths` |
| recall | 按名称、别名、摘要、标签、范围和正文匹配，支持中文二元、三元片段和一层关联 |
| save | 比对原文摘要，受控写入单个主题并同步索引 |
| index | 默认预览，`--check` 检查差异，`--apply` 仅重建标记内的内容 |
| check | 检查字段、索引、时效、重复、指针、敏感值线索和资产异常 |
| session-end / pending | 可选的会话收尾提醒，见 [接入方法](references/handoff.md) |
| archive / restore | 列出、预览或移动历史条目，默认不改动文件 |
| init / upgrade / deploy | 由技能安装目录执行，分别用于初始化、升级项目工具和分发技能 |

`recall --list` 展示原索引的所有状态。默认关键词检索只返回索引状态与日期一致的有效条目。`--status candidate` 查询待复核项，`--history` 追溯历史和撤销项，`--all` 扩展到全部已知状态与归档。检索在本地按需扫描，默认不生成缓存。敏感值检测只提供线索，切勿写入口令、令牌或私密测试数据。

旧命令 `init_memory.py`、`memfind.py`、`memcheck.py` 仍可使用。每个子命令支持 `--help`。回归测试、升级边界与分发步骤见 [接手指南](references/handoff.md)。

## 大项目的可选检索

在 memory_paths.json 顶层增加一个字段。每组词双向匹配，只扩展一层，按完整查询词匹配，英文忽略大小写。未经配置的词仍用子串和中文片段匹配，不做拼写纠正。

~~~json
{"synonyms": [["库存预留", "存货锁定"], ["rollback", "revert"]]}
~~~

~~~bash
python -B .memory/memory-kit/memory.py recall 存货锁定 --cache --explain
python -B benchmarks/recall.py --size 500
~~~

第二条命令从源码仓库运行。第一条命令显式允许在 kit 的 .local/ 目录生成 SQLite 文件。FTS5 预筛选二元片段摘要，候选条目仍从 Markdown 读取并校验。热查询仍会枚举文件并核对元数据。文件大小、标识、时间和索引行用于判断是否重新建索引。若外部工具保留全部元数据，去掉 --cache 直接核对，并在停止查询后删除 search-v1.sqlite3 重建。短查询、历史查询、模块不可用或缓存故障会回退到扫描。缓存可推知部分信息，不能当作加密存储，请勿提交。

基准使用 500 条合成记忆、10 组指定同义词和 20 次查询，每次一个目标。报告前五名命中数、含进程启动的中位耗时、首次建库耗时和参与排序的文件数。测试检查缓存与扫描排序一致，不能据此推断开放语义检索效果或真实项目的长期漂移率。项目的 L1 提醒以可信基线中的内容变化为依据，超过配置天数且未观察到 L2 变化时发出告警。

[MIT License](LICENSE)
