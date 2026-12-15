"""Public CLI regressions for the first tagged release."""
import datetime
import json
import sys
import unittest
import test_memory as base

sys.path.insert(0, str(base.SRC))
from memcore import redact, SECRET_RE, VERSION


class Release(base.Fixture):
    def sync(self):
        self.cmd("index", "--apply")

    def search(self, query, *args, code=0):
        return json.loads(self.cmd("recall", query, "--json", *args, code=code))

    def configure(self, **kwargs):
        cfg = json.loads(self.cfg.read_text(encoding="utf8"))
        cfg.update(kwargs)
        self.cfg.write_text(json.dumps(cfg), encoding="utf8")

    def test_version(self):
        self.assertEqual(self.cmd("--version").strip(), VERSION)
        self.assertEqual(json.loads(self.cmd("detect"))["kit_version"], VERSION)

    def test_no_default_cache(self):
        self.entry()
        self.sync()
        self.search("商品")
        self.assertFalse((self.kit/".local").exists())

    def test_synonyms_bidirectional_and_one_hop(self):
        self.entry(body="SKU")
        self.entry("other", body="货号")
        self.entry("third", body="库存单元")
        self.sync()
        self.configure(synonyms=[["sku","货号"],["货号","库存单元"]])
        rows = self.search("SKU", "--explain")["results"]
        self.assertEqual([r["base"] for r in rows], ["item.md", "other.md"])
        self.assertIn("同义词 货号", rows[1]["why"])
        self.assertEqual(self.search("货号")["total"], 3)

    def test_bad_groups(self):
        self.configure(synonyms=["oops"])
        self.cmd("recall", "oops", code=2)

    def test_cache_incremental(self):
        self.entry(body="回滚")
        p = self.entry("unchanged",body="无关条目")
        self.sync()
        self.configure(synonyms=[["rollback","回滚"]])
        cold = self.search("rollback", "--cache")
        if cold["search"]["engine"] != "fts5":
            self.skipTest("FTS5 unavailable")
        self.assertEqual(cold["search"]["refreshed"], 2)
        warm = self.search("回滚", "--cache")
        self.assertEqual(warm["search"]["refreshed"], 0)
        self.assertEqual(warm["search"]["read"], 1)
        self.entry(body="新内容")
        miss = self.search("回滚", "--cache", code=1)
        self.assertEqual(miss["search"]["refreshed"], 1)
        self.assertEqual(self.search("内容","--cache")["total"], 1)
        p.unlink()
        self.sync()
        self.search("无关条目","--cache",code=1)

    def test_cache_status_guard(self):
        self.entry()
        self.sync()
        self.search("商品", "--cache")
        self.entry(status="revoked")
        self.search("商品", "--cache", code=1)
        self.sync()
        self.search("商品", "--cache", code=1)
        self.search("商品", "--cache", "--history")

    def test_cache_parity(self):
        self.entry(extra="related: [other]", body="BatchUpload 交易记录")
        self.entry("other", body="依赖")
        rule = self.entry("policy", body="规范")
        rule.write_bytes(rule.read_bytes().replace(b"fact", b"rule").replace(b"shop", b"project"))
        self.sync()
        for term in ("如何处理交易", "atchUP", "交易", "易", "item", "batch"):
            with self.subTest(query=term):
                self.assertEqual(self.search(term,"--rules")["results"],
                                 self.search(term,"--rules","--cache")["results"])

    def test_broken_cache_fallback(self):
        self.entry()
        self.sync()
        folder = self.kit/".local"
        folder.mkdir()
        (folder/"search-v1.sqlite3").write_bytes(b"invalid cache")
        self.assertEqual(self.search("商品","--cache")["search"]["engine"], "scan")

    def test_end_hook(self):
        old = self.idx.read_bytes()
        self.assertEqual(self.cmd("pending","--hook"), "")
        self.cmd("session-end")
        self.assertFalse(json.loads(self.cmd("detect"))["pending"])
        self.cmd("session-end", "--apply")
        self.cmd("session-end", "--apply")
        self.assertTrue(json.loads(self.cmd("detect"))["pending"])
        self.assertIn("Memory Expert", self.cmd("pending", "--hook"))
        self.assertEqual((self.kit/".local/pending").read_bytes(), b"review\n")
        self.assertEqual(self.idx.read_bytes(), old)
        self.cmd("pending", "--clear")
        self.assertFalse(json.loads(self.cmd("detect"))["pending"])

    def test_primary_cannot_be_bypassed(self):
        self.init("--upgrade","--mode","primary-writer","--primary","maintainer")
        self.cmd("session-end","--apply",code=2)
        self.cmd("session-end","--apply","--actor","maintainer")
        self.cmd("pending","--clear",code=2)

    def test_create_and_update_from_recall(self):
        draft = self.root / "draft.md"
        self.entry().rename(draft)
        self.cmd("save","item.md","--input",draft,"--apply")
        sha = self.search("商品")["results"][0]["sha256"]
        draft.write_bytes(draft.read_bytes() + b"\nrevision")
        self.cmd("save","item.md","--input",draft,"--apply",code=2)
        self.cmd("save","item.md","--input",draft,"--apply","--expect",sha)
        self.cmd("save","item.md","--input",draft,"--apply","--expect",sha,code=2)

    def test_no_write_for_secret(self):
        p = self.entry(body="密码是 DummyValue000")
        draft = self.root/"draft.md"
        p.rename(draft)
        self.cmd("save","item.md","--input",draft,"--apply",code=2)
        self.assertFalse(p.exists())

    def test_pem_and_conn_not_in_output(self):
        secret = "NeverEchoThisFakeValue"
        self.entry(body="条目\nmysql://user:"+secret+"@localhost/db\n-----BEGIN PRIVATE KEY-----\n"
                   + secret + "\n-----END PRIVATE KEY-----")
        self.sync()
        out = self.cmd("check","--check-only",code=1)
        self.assertIn("私钥块",out)
        self.assertIn("连接串",out)
        self.assertNotIn(secret,out)
        self.assertNotIn(secret,self.cmd("recall","条目","--cache","--json"))

    def test_checkout_and_pending(self):
        self.init("--upgrade", "--l1", "docs")
        spec = self.root/"docs/spec.md"
        spec.write_text("one")
        self.check()
        spec.write_text("two")
        self.check()
        data = json.loads(self.man.read_text(encoding="utf8"))
        self.assertEqual(data["l1_pending_since"], base.TODAY)
        data["l1_pending_since"] = (datetime.date.today()-datetime.timedelta(days=4)).isoformat()
        self.man.write_text(json.dumps(data),encoding="utf8")
        self.check(code=1)
        self.entry()
        self.sync()
        self.check()
        self.assertNotIn("l1_pending_since", json.loads(self.man.read_text(encoding="utf8")))


class Masking(unittest.TestCase):
    def test_formats(self):
        fake = "SyntheticExample12345"
        for text in ("sk-"+fake, "Bearer "+fake, "密码是 "+fake, "Authorization: Basic "+fake,
                     'password="'+fake+'"', "mysql://test:"+fake+"@localhost", "api_key: "+fake,
                     "-----BEGIN RSA PRIVATE KEY-----\n"+fake):
            with self.subTest(prefix=text[:5]):
                self.assertRegex(text, SECRET_RE)
                self.assertNotIn(fake,redact(text))
        self.assertEqual(redact("AKIA"+"Q"*16), "***")

    def test_placeholders(self):
        for text in ("token=<TOKEN>", "password=***", "口令为<占位符>", "token=$API_KEY"):
            self.assertEqual(redact(text), text)
