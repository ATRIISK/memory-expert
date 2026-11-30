#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
init_memory.py — 为任意项目初始化三层记忆体系骨架

用法:
    # 标准档（三层）
    python init_memory.py --l1 <L1权威源目录> --l2 <L2记忆目录> --l3 <L3派生目录> [--name <项目名>]
    # 轻量档（只有 L2，适合小项目；后续可 --upgrade 补层）
    python init_memory.py --l2 <L2记忆目录> [--name <项目名>]
    # 轻量档升级为三层（只补缺的层与配置，不动已有条目）
    python init_memory.py --l2 <L2目录> --l1 <L1> --l3 <L3> --upgrade
    # 可移植配置（推荐跨工具/跨机器用）：路径写成相对 memory-kit/ 的相对路径
    python init_memory.py --l2 <L2> --l1 <L1> --l3 <L3> --upgrade --rel

动作:
    1. 创建目录（L2 含 archive/；L1/L3 按档位）
    2. L2 生成 MEMORY.md 索引模板 + SCHEMA.md（已存在则跳过，不覆盖）
    3. 生成 <L2 同级>/memory-kit/：memcheck.py + memory_paths.json（--upgrade 时合并更新 json，不覆盖已有 keys）
       + HARNESS-POINTERS.md（换工具接手时可直接复制的指针片段）
    4. L3 生成 MEMORY.md 指针模板（有 L3 时；路径相对本文件，换机器不用改）
"""
import argparse
import json
import os
import shutil
import sys

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATE_SCHEMS = os.path.join(SKILL_DIR, "references", "schema.md")
MEMCHECK_SRC = os.path.join(SKILL_DIR, "scripts", "memcheck.py")
MEMFIND_SRC = os.path.join(SKILL_DIR, "scripts", "memfind.py")

INDEX_TEMPLATE = """# {name} 项目记忆索引

> **索引与状态只维护在本文件**（派生侧只留指针，不复制内容）。
> 每条格式：`- [主题](文件.md) — 摘要 ｜ 状态 · 最后更新`
> 状态取值：**候选**（待复核）/ **有效**（可直接依赖）/ **历史**（已被后续轮次覆盖，仅留痕）/ **已撤销**（结论作废，勿引用）。
> 条目形态：【快照】现状与待办、【台账】现行口径一行一条、【规则】流程与红线、【事实】环境与工具。
> 读取顺序：先读本索引 → 按摘要判断相关 → 只读命中文件，**勿整目录全读**；历史轮次在 `archive/`（不进索引、默认不读）。

- [记忆与文档同步规范](keep-docs-in-sync.md) — 每轮落盘四步 + 写入五关 + L2 三段式控长 ｜ 有效 · {today}
"""

KEEP_DOCS_TEMPLATE = """---
name: keep-docs-in-sync
description: 记忆与文档同步流程规范（每轮落盘四步 + 写入五关 + 控长归档），每次更新记忆必须按此流程执行
scope: process:collab
type: rule
status: active
source:
  - "用户指示（项目启动时确认）"
updated: {today}
---

## 每轮落盘后的固定动作

1. **写 L1**{l1_line}：事实与交付物进权威源文档，唯一真相{no_l1_hint}。
2. **更新 L2**：条目 frontmatter 的 `status / updated / revisit_when` 同步；新结论进台账（`*-ledger.md`）一行一条，**不就地涂改旧结论**，被取代的改 `status: historical` 或移入 `archive/`。
3. **更新索引**：`MEMORY.md` 那一行的摘要与日期。
4. **跑校验**：`python {memcheck}` → **ERROR 必须为 0** 才算落盘完成（报告见同目录 `MEMORY-REPORT.md`；赶时间可用 `--quiet` 只看一行统计）。

## 写入五关（硬规则，缺一不可）

1. **核准事实再写**——不凭记忆或推测；对外汇报内容尤其如此。
2. **落对层**——事实/交付物 → L1{no_l1_hint2}，索引/主题条目 → L2{no_l3_hint}，不跨层堆放不重复。
3. **格式合规**——frontmatter 必填字段置顶层（见 SCHEMA.md）；索引行 `- [主题](文件.md) — 摘要 ｜ 状态 · 日期`；台账只追加不涂改。
4. **写后跑 memcheck，ERROR 必须为 0**。
5. **不并发改同一处**——后写者以已核准的最新事实为准。

## 控长与归档

- 单条目 ≤ 8000 字；超长拆三段：`<topic>.md`（快照，active）/ `<topic>-ledger.md`（台账，active）/ `archive/<topic>-archive.md`（historical，不进索引）。历史原文逐字搬运不改写。
- schema 全量约定见 `SCHEMA.md`。

## 红线

- 不得改动用户在交付文档中的手工编辑内容；疑似异常段落先问再动。
- 敏感值（口令/token/测试数据）不进任何记忆文件。
- 流程层面新增约定先与用户讨论再固化。
"""

L3_TEMPLATE = """# {name}（{tool_label}侧索引）

> 本文件**只留索引指针**，记忆主体在共享 L2：`{l2_rel}/MEMORY.md`（开工先读它，勿在此复制条目内容）。
> 路径相对本文件，换机器/换检出目录不必改动；本机绝对路径见 `{kit_rel}memory_paths.json`。
> 环境/命令等执行必备 → 写成 L2 的 env 条目，此处只留指针。

## 指针

- 共享记忆索引: `{l2_rel}/MEMORY.md`
- 校验工具: `{kit_rel}memcheck.py`（ERROR=0 才算落盘完成；接手或换工具后加 `--strict` 验收）

## 硬约束

- 本文件**上限 2000 字**。超了就是在往这里堆条目内容——那是第二真相，所有结论只能进 L2。

## 本侧日志

{log_hint}
"""

HOOKS_TEMPLATE = """# 可选：把校验挂到钩子上（默认不启用）

> 这套记忆的默认模式是「每轮手动落盘 + 手动跑校验」，短板就在"手动"——模型容易忘。
> 若你的工具支持钩子，可以把 `memcheck.py --quiet` 挂上去，让它自己提醒。
> 钩子只跑本目录的校验脚本（纯 stdlib、秒级、只读），不引入服务、不联网、不上传。

## 原则

- 触发点选「每轮结束」或「会话开始」；不要选「每次工具调用」（太频繁，纯噪音）
- 只跑 `memcheck.py --quiet`：单行输出，ERROR>0 时退出码 1
- **不让钩子写记忆**——写什么必须由人或模型判断，自动写只会灌噪音

## Claude Code

在项目 `.claude/settings.json` 里加（字段结构随版本变化，配完先手动跑一次确认生效）：

```json
{
  "hooks": {
    "Stop": [{
      "hooks": [{ "type": "command", "command": "python \\"<memory-kit 绝对路径>/memcheck.py\\" --quiet" }]
    }]
  }
}
```

钩子的工作目录不固定，路径**必须写绝对路径**（换机器后需改这一处；`memory_paths.json` 里的相对路径不受影响）。

`Stop` 在每轮回答结束时触发；退出码非 0 会把输出反馈给模型，形成"没修完不结束"的闭环。

## 其他工具

Cursor / Trae / Qoder / Windsurf 的钩子或规则机制各不相同，原则一致：选轮末或会话起、
只跑校验、不让它写文件。没有钩子机制时退化为在规则文件里写一句
「每轮结束前跑 `memcheck.py --quiet`」。

## 维护提示

钩子挂上后 `MEMORY-REPORT.md` 不会每次刷新（`--quiet` 不写报告）。
需要完整报告时手动跑一次不带 `--quiet` 的。
"""

HARNESS_TEMPLATE = """# 跨工具接入指针（{name}）

> 换任何新工具接手本项目时，把下面那段贴进该工具的**项目规则文件**即可，不需要重建记忆。
> 常见落点（以各工具当前版本为准）：Claude Code `CLAUDE.md`、Codex `AGENTS.md`、
> Cursor `.cursor/rules/`、Trae `.trae/rules/`、Windsurf `.windsurfrules`。
> 若该文件是他人手工维护的规范文件，只追加不改写，或改为开工时口头交代。

## 复制这段

```
本项目长期记忆在共享 L2：`{l2_note}/MEMORY.md`（相对 memory-kit/）。
开工先读这个索引，按摘要挑命中条目再读正文，不要整目录全读。
新增结论：先写 L2 条目 + 更新索引，再跑 `python memory-kit/memcheck.py --quiet`，ERROR=0 才算完成。
不要在本工具的规则文件里复制条目内容——只留指针，否则会产生第二真相。
```

## 接手前必做

1. 跑 `python memory-kit/memcheck.py --strict`，WARN 未清零先查清（尤其「资产完整性」的条目丢失项）。
2. 读 `MEMORY-REPORT.md` 的「路径解析」段，确认 L1/L2/L3 指向的是你以为的那几个目录。
3. 若目录整体搬过位置，用 `--base <新项目根>` 或环境变量 `MEMORY_BASE` 覆盖，不必改 json。
"""


def resolve_path(p, base):
    """与 memcheck.py 同规则：支持 ~ 展开 / ${ENV} 变量 / 相对 base。"""
    if not p:
        return p
    p = os.path.expandvars(os.path.expanduser(str(p)))
    return os.path.normpath(p if os.path.isabs(p) else os.path.join(base, p))


def safe_rel(target, base):
    """相对路径，正斜杠。Windows 跨盘符时 relpath 会抛 ValueError，降级为绝对路径。"""
    try:
        return os.path.relpath(target, base).replace("\\", "/")
    except ValueError:
        return os.path.abspath(target).replace("\\", "/")


def to_cfg_path(target, kit, use_rel):
    """配置里的路径形态：--rel 写相对 kit 目录的相对路径（正斜杠，跨平台可读）。"""
    if not use_rel:
        return os.path.abspath(target)
    rel = safe_rel(target, kit)
    if os.path.isabs(rel):
        print(f"  [提示] {target} 与 memory-kit 不同盘符，无法相对化，沿用绝对路径")
    return rel


def write_if_missing(path, content):
    if os.path.exists(path):
        print(f"  [跳过] 已存在: {path}")
        return False
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    print(f"  [创建] {path}")
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--l1", default=None, help="L1 权威源目录（缺省=轻量档）")
    ap.add_argument("--l2", required=True, help="L2 记忆层目录（索引+条目所在）")
    ap.add_argument("--l3", action="append", default=None,
                    help="L3 派生层目录；跨应用时每个工具传一次（--l3 <工具A> --l3 <工具B>），缺省=轻量档")
    ap.add_argument("--name", default="项目", help="项目名（用于模板标题）")
    ap.add_argument("--upgrade", action="store_true",
                    help="升级已有轻量档为三层：只补缺的层与配置，不覆盖不搬移已有条目")
    ap.add_argument("--rel", action="store_true",
                    help="memory_paths.json 里写相对 memory-kit/ 的相对路径并记 base='.'；"
                         "换机器/换检出目录不用改配置，也可把已有绝对路径一次性迁移过来")
    args = ap.parse_args()

    import datetime
    today = datetime.date.today().strftime("%Y-%m-%d")
    l2 = os.path.abspath(args.l2)
    l1 = os.path.abspath(args.l1) if args.l1 else None
    l3_list = [os.path.abspath(d) for d in args.l3] if args.l3 else []
    lite = not (l1 and l3_list)

    print(f"初始化记忆体系：{args.name}（{'轻量档' if lite else '标准三层'}{' · 升级' if args.upgrade else ''}）"
          + (f" · 跨应用 {len(l3_list)} 个 L3" if len(l3_list) > 1 else ""))
    for d in [l2, os.path.join(l2, "archive")] + ([l1] if l1 else []) + l3_list:
        os.makedirs(d, exist_ok=True)
        print(f"  [目录] {d}")

    # L2 索引 + 规范条目 + SCHEMA（upgrade 时已存在则全部跳过）
    write_if_missing(os.path.join(l2, "MEMORY.md"), INDEX_TEMPLATE.format(name=args.name, today=today))
    no_l1_hint = "（轻量档无 L1：出处写文件路径/commit，靠 source 字段承担唯一真相）" if not l1 else ""
    write_if_missing(os.path.join(l2, "keep-docs-in-sync.md"),
                     KEEP_DOCS_TEMPLATE.format(
                         today=today,
                         l1_line=f"（{l1}）" if l1 else "",
                         no_l1_hint=no_l1_hint,
                         no_l1_hint2="" if l1 else "（轻量档：出处进条目 source 字段）",
                         no_l3_hint="，指针 + 执行必备 → L3" if l3_list else "（轻量档无 L3）",
                         memcheck=os.path.join((os.path.dirname(l2) if os.path.basename(l2) == "memory" else l2), "memory-kit", "memcheck.py")))
    if os.path.exists(TEMPLATE_SCHEMS):
        write_if_missing(os.path.join(l2, "SCHEMA.md"), open(TEMPLATE_SCHEMS, encoding="utf-8").read())

    # memory-kit：memcheck + 路径配置（upgrade 时合并 json，不覆盖已有 keys）
    # 落点约定：l2 目录名是 memory 则 kit 放其同级（.claude/memory -> .claude/memory-kit）；
    # 否则（轻量档自定义目录名）kit 放 l2 内部，自包含可整体拷走。
    if os.path.basename(l2) == "memory":
        kit = os.path.join(os.path.dirname(l2), "memory-kit")
    else:
        kit = os.path.join(l2, "memory-kit")
    os.makedirs(kit, exist_ok=True)
    for src in (MEMCHECK_SRC, MEMFIND_SRC):
        if os.path.exists(src):
            dst = os.path.join(kit, os.path.basename(src))
            shutil.copy(src, dst)
            print(f"  [更新] {dst}")
    paths_file = os.path.join(kit, "memory_paths.json")
    cfg = {}
    if os.path.exists(paths_file):
        with open(paths_file, encoding="utf-8") as f:
            cfg = json.load(f)
    cfg.setdefault("name", args.name)

    def norm_list(vals):
        """把已有配置里的路径（绝对或相对）统一解析成绝对并去重，避免同一目录登记两次。"""
        if isinstance(vals, str):
            vals = [vals]
        if not isinstance(vals, list):
            vals = []
        out, seen = [], set()
        for v in vals:
            a = resolve_path(v, kit)
            if a and a not in seen:
                seen.add(a)
                out.append(a)
        return out

    l1_all = norm_list(cfg.get("l1", []))
    if l1 and l1 not in l1_all:
        l1_all.append(l1)
    l3_all = norm_list(cfg.get("l3", []))
    for d in l3_list:
        if d not in l3_all:
            l3_all.append(d)

    if args.rel:
        # 迁移/新建都用同一套：全部改写成相对 kit 的相对路径，锚点记为 kit 目录
        cfg["base"] = "."
        cfg["l2"] = to_cfg_path(l2, kit, True)
        if l1_all:
            cfg["l1"] = [to_cfg_path(d, kit, True) for d in l1_all]
        if l3_all:
            cfg["l3"] = [to_cfg_path(d, kit, True) for d in l3_all]
        print("  [路径] 已尽量改写为相对 memory-kit/ 的相对路径（base=\".\"；跨盘项保留绝对路径），换机器不必改配置")
    else:
        cfg.pop("base", None)
        cfg["l2"] = l2
        if l1_all:
            cfg["l1"] = l1_all
        if l3_all:
            cfg["l3"] = l3_all
    with open(paths_file, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    print(f"  [创建/更新] {paths_file}")

    # L3 指针文件（跨应用：每工具一个 L3，各放指向共享 L2 的指针）
    def l3_label(d):
        base = os.path.basename(os.path.normpath(d))
        if base == "memory":
            parent = os.path.basename(os.path.dirname(os.path.normpath(d)))
            return f"{parent}/{base}" if parent else base
        return base

    for d in l3_list:
        write_if_missing(os.path.join(d, "MEMORY.md"),
                         L3_TEMPLATE.format(
                             name=args.name,
                             tool_label=l3_label(d),
                             l2_rel=safe_rel(l2, d),
                             kit_rel=safe_rel(kit, d).rstrip("/") + "/",
                             log_hint="- 本侧目录下 `YYYY-MM-DD.md`：append-only 执行日志，"
                                      "只记当轮过程与踩坑，不进索引。"))

    # 换工具接手用的指针片段：只写 kit 内，不碰项目里任何规范文件（如 AGENTS.md）
    write_if_missing(os.path.join(kit, "HARNESS-POINTERS.md"),
                     HARNESS_TEMPLATE.format(
                         name=args.name,
                         l2_note=safe_rel(l2, kit)))

    # 可选钩子配置片段（默认不启用，只提供现成写法）
    write_if_missing(os.path.join(kit, "HOOKS.md"), HOOKS_TEMPLATE)

    print("\n完成。落点：")
    if l1:
        print(f"  L1 权威源: {l1}")
    print(f"  L2 记忆层: {l2}{'（跨应用共享，唯一索引）' if len(l3_list) > 1 else ''}")
    for d in l3_list:
        print(f"  L3 派生层: {d}")
    print(f"  校验工具:  {os.path.join(kit, 'memcheck.py')}（读同目录 memory_paths.json 取路径）")
    print(f"  接入片段:  {os.path.join(kit, 'HARNESS-POINTERS.md')}（换工具接手时复制其中的指针）")
    if not args.rel:
        print("  提示: 加 --rel 可把配置改成相对路径，换机器/换检出目录后不用改 json")
    if lite:
        print("  （轻量档提示：条目变多或出现权威文档源后，可 --upgrade --l1/--l3 补建，不动已有条目）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
