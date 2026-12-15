from pathlib import Path
import json
import sys
import unittest
import test_memory as base

sys.path.insert(0, str(base.SRC))
from memcore import parse_fm, valid_date, aligned, atomic, locked, digest
from memfind import rank


class Flow(base.Fixture):
    def sync(self):
        self.cmd("index", "--apply")

    def test_light(self):
        self.assertEqual([p.name for p in self.l2.glob("*.md")], ["MEMORY.md"])
        self.assertFalse((self.l2 / 'archive').exists())
        self.assertFalse((self.kit / 'HOOKS.md').exists())
        self.check()

    def test_upgrade(self):
        before = self.idx.read_bytes()
        self.init('--upgrade', '--l1', 'docs', '--l3', '工具 一', '--l3', 'other')
        self.assertEqual(self.idx.read_bytes(), before)
        self.check()

    def test_cannot_upgrade_local(self):
        script = self.kit / 'memfind.py'
        script.write_text('# local')
        self.init('--upgrade', code=2)
        self.assertEqual(script.read_text(), '# local')

    def test_detect(self):
        self.assertEqual(Path(json.loads(self.cmd('detect'))['l2']), self.l2)

    def test_ambiguous(self):
        alt = self.root/'memory-kit'
        alt.mkdir()
        (alt/'memory_paths.json').write_text('{}')
        self.cmd('detect', code=2)
        self.cmd('detect', '--paths', self.cfg)

    def test_git_boundary(self):
        child = self.root/'nested'
        (child/'.git').mkdir(parents=True)
        self.root = child
        self.cmd('detect', code=2)

    def test_check_only(self):
        self.cmd('check', '--check-only')
        self.assertFalse(self.man.exists())
        self.assertFalse((self.kit/'MEMORY-REPORT.md').exists())

    def test_manifest_stable(self):
        self.check()
        stamp = self.man.stat().st_mtime_ns
        self.check()
        self.assertEqual(self.man.stat().st_mtime_ns, stamp)

    def test_invalid_baseline(self):
        self.man.write_text('{')
        self.check(code=1)
        self.assertEqual(self.man.read_text(), '{')

    def test_shrink(self):
        p = self.entry(body='字'*600)
        self.sync()
        self.check()
        self.entry(body='字')
        for _ in range(2):
            self.check(code=1)
        self.check('--accept-changes')
        self.check()

    def test_accept_cannot_hide_errors(self):
        self.entry()
        self.check('--accept-changes', code=1)

    def test_preserve_handwritten(self):
        self.idx.write_bytes(b'custom\r\n'+self.idx.read_bytes()+b'\r\nfooter')
        self.entry()
        self.cmd('index', '--check', code=1)
        self.sync()
        self.assertTrue(self.idx.read_bytes().startswith(b'custom\r\n'))
        self.assertTrue(self.idx.read_bytes().endswith(b'\r\nfooter'))
        self.check()

    def test_manual_index(self):
        self.idx.write_text('# custom')
        self.cmd('index', '--apply', code=2)
        self.assertEqual(self.idx.read_text(), '# custom')

    def test_duplicate(self):
        self.entry()
        self.sync()
        self.idx.write_bytes(self.idx.read_bytes()*2)
        self.check(code=1)
        self.cmd('recall', '商品', code=2)

    def test_illegal_link(self):
        self.entry()
        self.sync()
        self.idx.write_bytes(self.idx.read_bytes().replace(b'(item.md)', b'(../item.md)'))
        self.check(code=1)

    def test_conflicting_status(self):
        self.entry()
        self.sync()
        self.entry(status='revoked')
        self.cmd('recall', '商品', code=1)
        self.check(code=1)

    def test_conflicting_date(self):
        self.entry()
        self.sync()
        self.idx.write_bytes(self.idx.read_bytes().replace(base.TODAY.encode(), b'2001-01-01'))
        self.check(code=1)

    def test_invalid_date(self):
        self.entry(extra="verified_at: 2026-02-30")
        self.sync()
        self.check(code=1)

    def test_candidate(self):
        self.entry(status='candidate')
        self.sync()
        self.cmd('recall', '商品', code=1)
        self.cmd('recall', '--status', 'candidate', '商品')

    def test_archive(self):
        p = self.entry(status='revoked')
        before = p.read_bytes()
        self.sync()
        self.check()
        self.cmd('archive', p.name)
        self.assertTrue(p.exists())
        self.cmd('archive', p.name, '--apply')
        self.check()
        self.cmd('recall', '商品', code=1)
        self.assertIn('archive/item.md', self.cmd('recall', '--history', '商品'))
        self.cmd('restore', p.name, '--apply')
        self.assertEqual(before, p.read_bytes())
        self.check()
        self.cmd('recall', '商品', code=1)

    def test_active_cannot_archive(self):
        p = self.entry()
        self.sync()
        self.cmd('archive', p.name, '--apply', code=2)
        self.assertTrue(p.exists())

    def test_archive_escape(self):
        self.cmd('archive', '../MEMORY.md', '--apply', code=2)

    def test_alias(self):
        self.entry(extra="aliases:\n  - 旧名称\n  - 批量导入")
        self.sync()
        self.assertIn("别名", self.cmd("recall", "旧名称", "--explain"))

    def test_relation(self):
        self.entry(extra="related: [other]")
        self.entry('other', body='其他')
        self.sync()
        self.assertIn('other.md', self.cmd('recall', '商品'))

    def test_scope(self):
        self.entry()
        self.sync()
        self.cmd('recall', '商品', '--scope', 'other', code=1)

    def test_rules_budget(self):
        self.init('--upgrade', '--l3', 'tool')
        p = self.entry()
        p.write_bytes(p.read_bytes().replace(b'shop', b'project').replace(b'fact', b'rule'))
        self.sync()
        self.cmd('recall', '--rules')
        r = json.loads(self.cmd('recall','--rules','--json','--budget','1',code=1))
        self.assertEqual(r['omitted_rules'], ['item.md'])

    def test_no_cross_scope_by_name(self):
        self.entry()
        self.sync()
        self.cmd('recall', '商品', '--scope', 'sho', code=1)

    def test_save(self):
        p = self.entry()
        source = self.root/'draft.md'
        p.rename(source)
        self.cmd('save', p.name, '--expect', 'new', '--input', source, '--apply')
        self.check()
        self.assertEqual(self.cmd('save', p.name).strip(), digest(source.read_bytes()))
        self.cmd('save', p.name, '--expect', 'new', '--input', source, '--apply', code=2)

    def test_save_rollback(self):
        p = self.entry()
        self.sync()
        old = p.read_bytes()
        idx = self.idx.read_bytes()
        draft = self.root/'draft.md'
        draft.write_bytes(old.replace(b'fact', b'bad'))
        self.cmd('save', p.name, '--expect', digest(old), '--input', draft, '--apply', code=2)
        self.assertEqual(old, p.read_bytes())
        self.assertEqual(idx, self.idx.read_bytes())

    def test_primary(self):
        self.init('--upgrade', '--mode', 'primary-writer', '--primary', 'one')
        self.check('--actor', 'two', code=2)
        self.check('--check-only')
        self.cmd('index', '--apply', code=2)
        self.check('--actor', 'one')

    def test_busy(self):
        with locked(self.kit):
            self.check(code=2)
            self.cmd('index', '--apply', code=2)
        self.check()

    def test_pointer_conflict(self):
        self.init('--upgrade', '--l3', 'tool')
        p = self.root/'tool/MEMORY.md'
        p.write_bytes(p.read_bytes()+b'\nwrong/MEMORY.md')
        self.check(code=1)

    def test_report_protection(self):
        path = self.root/'existing.md'
        path.write_text('manual')
        self.cmd('check','--report',path,code=2)
        self.assertEqual(path.read_text(),'manual')

    def test_secret(self):
        self.entry(body='password='+'TestOnly12345')
        self.sync()
        self.cmd('check',code=1)
        self.assertNotIn('TestOnly12345', (self.kit/'MEMORY-REPORT.md').read_text(encoding='utf8'))

    def test_duplicate_id(self):
        self.entry(extra='id: stable')
        self.entry('item2',extra='id: stable')
        self.sync()
        self.check(code=1)

    def test_compare_before_write(self):
        before = self.idx.read_bytes()
        with self.assertRaises(ValueError):
            atomic(self.idx, b'overwrite', b'stale')
        self.assertEqual(self.idx.read_bytes(),before)


    def test_fixed_recall(self):
        topics = [
            ('price', '商品价格分币换算', '商品定价', '分币换算怎么处理'),
            ('stock', '商品库存不足时拒绝下单', '存货管理', '商品库存不足怎么办'),
            ('batch', '商品批量导入字段约束', 'Excel上传', 'excel上传'),
            ('return', '订单售后退货与退款', '售后处理', '售后退货'),
            ('cancel', '订单取消时间限制', '超时关闭', '超时关闭'),
            ('pay', '订单支付回调幂等', 'PaymentNotify', 'paymentnotify'),
            ('role', '用户角色权限边界', '鉴权限制', '角色权限检查'),
            ('login', '用户登录验证码', '登录校验', '登录验证码'),
            ('language', '多语言翻译规则', '国际化', '国际化'),
            ('upload', '图片上传大小限制', '媒体文件', '图片上传大小'),
        ]
        for name, body, alias, _ in topics:
            self.entry(name, extra="aliases: " + alias, body=body)
        self.entry('old', status='revoked', body=' '.join(t[3] for t in topics))
        self.sync()
        for name, _, _, query in topics:
            with self.subTest(query=query):
                result = json.loads(self.cmd("recall", "--json", "--limit", "5", query))
                names = [r["base"] for r in result["results"]]
                self.assertIn(name + ".md", names)
                self.assertNotIn("old.md", names)

    def test_upgrade_rollback(self):
        before = self.cfg.read_bytes()
        self.entry()
        self.init('--upgrade', '--l3', 'extra', code=2)
        self.assertEqual(self.cfg.read_bytes(), before)
        self.assertFalse((self.root/'extra/MEMORY.md').exists())

    def test_upgrade_dry_run(self):
        self.init('--upgrade','--dry-run','--l1','newdocs')
        self.assertFalse((self.root/'newdocs').exists())

    def test_sensitive_snippet(self):
        self.entry(body="商品价格 Token=FakeOnly123456")
        self.sync()
        r = self.cmd('recall', '商品价格', '--json')
        self.assertNotIn("FakeOnly123456", r)

    def test_invalid_legacy_marker(self):
        self.idx.write_text("# manual\\n<!-- MEMORY-AUTO:END -->")
        self.check(code=1)

    def test_no_default_history(self):
        self.entry(status='historical')
        self.sync()
        self.cmd('recall','商品',code=1)
        self.cmd('recall','商品','--history')


class Format(unittest.TestCase):
    def test_bom(self):
        self.assertEqual(parse_fm('\ufeff---\r\nstatus: active\r\n---\r\nbody')[1], 'body')

    def test_nested(self):
        self.assertEqual(parse_fm('---\nmetadata:\n  status: revoked\n---\n')[0], {'metadata':''})

    def test_duplicate_key(self):
        with self.assertRaises(ValueError):
            parse_fm('---\nstatus: active\nstatus: revoked\n---\n')

    def test_short_date(self):
        self.assertTrue(aligned(dict(status='active',updated='2026-01-01'),' ｜ 有效 · 01-01'))

    def test_bad_date(self):
        self.assertFalse(valid_date('2026-02-29'))

    def test_grams(self):
        self.assertGreater(rank(['如何处理商品价格'], [], '商品价格')[0], 0)

    def test_no_match(self):
        self.assertEqual(rank(['库存'], [], '订单')[0], 0)
