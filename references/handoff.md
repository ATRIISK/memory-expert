# 换工具 / 换机器接手（handoff）

> 主文件只留指针，细节在此。前提认知：记忆不靠工具间通信传播，靠"同一份文本 + 一次验收"。

## 接手四步

1. **给新工具一个指针** —— 把 `memory-kit/HARNESS-POINTERS.md` 里那段贴进它的项目规则文件，或开工时口头交代一次。原工具卸载、换机器都不影响：入口不承载信息，所以入口可再生。
2. **先验收再开工** —— `python memory-kit/memcheck.py --strict`，WARN 未清零先查清；再读报告「路径解析」段，确认 L1/L2/L3 指向的是你以为的那几个目录。
3. **信基线，不信印象** —— 报告「资产完整性」报「条目丢失」时先 `git log` / `git diff` 找回，**不要凭记忆重写**（重写会丢 `source` 与状态机历史）。
4. **路径出问题不改 json** —— 用 `--base <memory-kit 目录>` 或 `MEMORY_BASE` 覆盖锚点；新项目一律 `--rel`。

## 分发到其他 harness（skill 本体不会自动更新）

各 harness 的 skill 目录彼此独立，改完源仓库不会自动扩散到别处。分发用 `scripts/deploy.py`：

```bash
python scripts/deploy.py            # 只检查：列出每处的落后文件（dry-run，默认）
python scripts/deploy.py --apply    # 实际写入落后的文件
python scripts/deploy.py --target ~/.trae/skills/memory-expert   # 追加非默认位置
```

默认扫描 `~/.workbuddy`、`~/.claude`、`~/.qoder-cn`、`~/.qoder`、`~/.trae`、`~/.cursor`、`~/.agents`、`~/.codex`
下的 `skills/memory-expert`，不存在的跳过。只同步 `SKILL.md` + `references/*.md` + `scripts/*.py`，
不碰目标目录里的报告与缓存。

**为什么不直接做符号链接**：`mklink /J` 能让一次更新全生效，但 `rm -rf` 在部分工具下会穿透
junction 递归删掉源目录内容，风险不对称。复制虽要手动跑，但出错最多是版本旧，不会丢文件。

## 路径排查

- `--base` / `MEMORY_BASE` 传的是 **memory-kit 目录本身**，不是项目根。弄反会直接报「L2 目录不存在」，不会静默走偏。
- Windows 跨盘符无法相对化，`--rel` 会保留绝对路径并打印提示。
- 报告「路径解析」段列出解析后的三层绝对路径，是排查第一现场。

## 自测（改脚本后必跑）

`python scripts/selftest.py` —— 11 条用例在临时目录跑完整链路（初始化 → 基线 → 删条目 → 截断 → strict → 搬移 → 检索 → 落盘落后），全绿再发布。`-v` 看原始输出。

## 边界

它保证「一份可被校验的单一真相」，不保证工具间自动同步。真正的兜底是 L2 入 git + 每轮跑校验。
