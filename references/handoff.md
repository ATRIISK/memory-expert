# 项目接手、升级和恢复

## 接手只读

1. 从目标项目运行技能的 `scripts/memory.py detect`。显式 `--paths 文件` 优先。项目 kit 的脚本默认绑定同目录配置。技能脚本向上查找 `.memory/memory-kit`、`memory-kit`、`.claude/memory-kit`，遇到 Git 根或 .memory 边界停止。多个候选必须明确选择。没有配置时按已知项目指针手工读取，别切到其他项目。
2. 查看 `check --strict --check-only` 输出中的实际路径。配置锚点依次取 `--base`、`MEMORY_BASE`、配置 base、配置文件目录。路径失效先检查锚点，跨盘绝对路径需单独核实。`--paths` 选择的配置所在目录也决定报告、锁和基线位置。
3. 先读项目索引，再按任务选条目。检索时 `--rules` 优先保留项目规则，`--budget` 以结果的 UTF-8 字节数除以 3 粗估 token，不含外层包装。结果不全时先补读被省略的规则。

## 校验与恢复

- `check --check-only` 只输出，不写报告和基线。`--quiet` 单独用会在通过后维护基线。`--no-manifest` 禁写基线，仍可生成报告。`--strict` 将全部告警视为失败。退出码 0 通过，1 校验未过，2 路径、参数或执行异常。
- `memory_manifest.json` 记录相对标签、字数和摘要，不含正文。建议和 `memory_paths.json` 一起版本管理。首次生成前先确认目录完整。基线缺失时检查器无法推断之前有哪些文件。
- 发现消失、明显截断或损坏时保留原基线。先查 Git 差异和历史，再找可信备份、归档与原始出处。若人为改名或删除，逐项核准全部资产变化后才能显式 `check --accept-changes --strict`。这个参数一次认可全部消失和缩水，不绕过其他错误。基线损坏须恢复原文件。
- `.memory.lock` 残留时先确认无写入进程，再核对条目、索引和基线，人工处理残留锁。冲突或中断后不要凭印象重建。

## 可选收尾提示

只在可信项目中显式启用。按 [Claude Code hooks](https://code.claude.com/docs/en/hooks) 将以下配置合并进项目 .claude/settings.local.json。示例假定命令从项目根运行。其他工作目录请改用经核实的绝对路径。按需替换 Python 启动命令。主写模式须由登记写入工具在 session-end 命令中指定 --actor。

~~~json
{
  "hooks": {
    "SessionEnd": [{"hooks": [{"type": "command", "command": "python -B -X utf8 .memory/memory-kit/memory.py session-end --apply"}]}],
    "SessionStart": [{"hooks": [{"type": "command", "command": "python -B -X utf8 .memory/memory-kit/memory.py pending --hook"}]}]
  }
}
~~~

SessionEnd 的输出不会成为对话提示。它每次仅在工具目录的 .local/pending 留一个固定标记，多次退出合并为一个，不读取聊天内容。SessionStart 把待复核提示加入上下文。其他工具可运行 detect 查看 pending。即使只读会话也可能留下提醒。核准并处理后用 pending --clear 清除。移除这两个 hook 即停用。没有自动提取或保存事实的后台任务。

## 升级项目

通过技能入口的 `--version` 查看版本，通过 `detect` 比较 version 与 kit_version，旧配置未登记版本时显示 null。先备份或确认版本库可恢复。`upgrade --l2 .memory --dry-run` 预览，核对后去掉试算参数。更新已登记摘要匹配的脚本或上一发布版 e8b763a 的原版脚本，补齐缺少的工具，不覆盖定制脚本或重写既有索引。升级变更会在锁内严格验收，失败尝试恢复本次写入前的文件，已创建的空目录可能保留。遇到定制版本，先在项目副本比较和合并，不能用重新初始化代替。旧手工索引见 [格式约定](schema.md)。

## 发布技能

从技能源码仓库运行。先检查各工具安装目录的本地差异，保留用户定制。分发只更新技能包，业务项目的 kit 另行按需升级。

```bash
python -B scripts/selftest.py
python -B -m unittest discover -s tests
python -B scripts/deploy.py
python -B scripts/deploy.py --apply
python -B scripts/deploy.py --check
```

默认只检查已存在的安装目录。`--target` 追加目录，不限制默认目标。安装目录不带仓库测试集，可运行自带 selftest。
