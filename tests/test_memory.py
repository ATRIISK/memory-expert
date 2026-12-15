"""Each case gets a disposable project."""
import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SRC = Path(__file__).resolve().parents[1] / 'scripts'
TODAY = datetime.date.today().isoformat()


class Fixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.l2 = self.root / '.memory'
        self.kit = self.l2 / 'memory-kit'
        self.idx = self.l2 / 'MEMORY.md'
        self.man = self.kit / 'memory_manifest.json'
        self.cfg = self.kit / 'memory_paths.json'
        self.init()

    def call(self, script, *args, code=0):
        env = dict(os.environ)
        env.pop('MEMORY_BASE', None)
        p = subprocess.run([sys.executable, '-B', '-X', 'utf8', script, *args],
                           cwd=self.root, env=env, encoding='utf8', capture_output=True)
        self.assertEqual(p.returncode, code, p.stdout + p.stderr)
        self.assertNotIn('Traceback', p.stderr)
        return p.stdout

    def init(self, *args, **kw):
        return self.call(SRC/'init_memory.py', '--l2', self.l2, '--rel', *args, **kw)

    def cmd(self, *args, **kw):
        return self.call(SRC/'memory.py', *args, **kw)

    def check(self, *args, **kw):
        return self.call(self.kit/'memcheck.py', '--strict', '--quiet', *args, **kw)

    def entry(self, name='item', status='active', extra='', body='商品价格'):
        path = self.l2/(name+'.md')
        path.write_text(f'---\nname: {name}\ndescription: {name}说明\nscope: shop\ntype: fact\n'
                        f'status: {status}\nsource: docs\nupdated: {TODAY}\n{extra}\n---\n{body}', encoding='utf8')
        return path


class Project(Fixture):
    def test_loss_persists(self):
        p = self.entry()
        self.idx.write_text(f'- [item](item.md) — item说明 ｜ 有效 · {TODAY}\n', encoding='utf8')
        self.check()
        before = self.man.read_bytes()
        p.unlink()
        self.idx.write_text('# empty')
        for _ in range(2):
            self.check(code=1)
            self.assertEqual(before, self.man.read_bytes())

    def test_wrong_pointer(self):
        self.init('--upgrade', '--l3', 'tool')
        (self.root/'tool/MEMORY.md').write_text('../wrong/MEMORY.md')
        self.check(code=1)

    def test_status_conflict(self):
        self.entry(status='revoked')
        self.idx.write_text(f'- [item](item.md) — item说明 ｜ 有效 · {TODAY}\n', encoding='utf8')
        self.check(code=1)

    def test_revoked_hidden(self):
        self.entry(status='revoked')
        self.call(self.kit/'memfind.py', '商品价格', code=1)

    def test_protect_script(self):
        script = self.kit/'memcheck.py'
        script.write_text('# local')
        self.init()
        self.assertEqual(script.read_text(), '# local')
