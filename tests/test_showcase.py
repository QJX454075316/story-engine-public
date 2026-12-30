import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from showcase.demo import make_sample, run_demo


def call(root, name, arguments, allow=False):
    req = {"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":name,"arguments":arguments}}
    cmd = [sys.executable, "-m", "showcase.mcp", "--workspace", str(root)]
    if allow:
        cmd.append("--allow-fact-write")
    proc = subprocess.run(cmd, input=json.dumps(req)+"\n", text=True, encoding="utf-8",
                          capture_output=True, timeout=15, check=True)
    r = json.loads(proc.stdout)["result"]
    return r.get("isError", False), json.loads(r["content"][0]["text"])


class ShowcaseIntegrationTest(unittest.TestCase):
    def test_offline_demo(self):
        result = asyncio.run(run_demo())
        self.assertEqual(result["checkpoint"]["successful"], 15)
        self.assertEqual(result["checkpoint"]["repeat_stage_executions_avoided"], 30)
        self.assertEqual(result["scheduling"]["peak_active"], 2)
        self.assertEqual(len(result["mcp"]["tools"]), 7)
        self.assertLessEqual(result["context"]["after"], result["context"]["budget"])

    def test_write_protection_and_explicit_opt_in(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/"work"
            make_sample(root)
            facts=root/".novel/facts.json"
            chapter=root/"chapters/001.json"
            original_facts,original_chapter=facts.read_bytes(),chapter.read_bytes()
            error,_=call(root,"sync_facts",{"mode":"write"})
            self.assertTrue(error)
            self.assertEqual(facts.read_bytes(), original_facts)
            error,data=call(root,"sync_facts",{"mode":"write"},allow=True)
            self.assertFalse(error,data)
            self.assertTrue(data["written"])
            self.assertEqual(chapter.read_bytes(),original_chapter)
            self.assertNotEqual(facts.read_bytes(),original_facts)

    def test_no_outside_workspace_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/"a"
            other=Path(tmp)/"b"
            make_sample(root); make_sample(other)
            facts=other/".novel/facts.json"
            before=facts.read_bytes()
            error,_=call(root,"sync_facts",{"mode":"write","work_path":str(other)},allow=True)
            self.assertTrue(error)
            self.assertEqual(facts.read_bytes(),before)

    def test_symlink_refused_at_launch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/"a"
            make_sample(root)
            try:
                (root/"link").symlink_to(Path(tmp)/"elsewhere")
            except (OSError,NotImplementedError):
                self.skipTest("symlinks unavailable")
            proc=subprocess.run([sys.executable,"-m","showcase.mcp","--workspace",str(root)],
                input="",text=True,encoding="utf-8",capture_output=True,timeout=15)
            self.assertNotEqual(proc.returncode,0)
            self.assertIn("symbolic link",proc.stderr)


if __name__ == "__main__":
    unittest.main()
