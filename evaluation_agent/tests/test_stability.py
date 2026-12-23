import json
import tempfile
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from contextlib import redirect_stdout
import io
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
import course
import deepseek
from ds_api import ReviewError
from test_course import Client


class StabilityTests(unittest.TestCase):
    def test_lock_rejects_changed_digest(self):
        self.assertTrue(course.verify_standard())
        bad=json.loads(course.LOCK.read_bytes())
        bad["files"]["config/scoring.json"]="invalid"
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"standard.lock.json"
            course.dump(path,bad)
            with patch.object(course,"LOCK",path),self.assertRaises(ReviewError):
                course.verify_standard()

    @unittest.skipUnless((Path(__file__).resolve().parents[1]/"evidence/latest.txt").is_file(), "需要项目历史材料或本地采集快照")
    def test_batch_keeps_hints_fixed_and_saves_deviations(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            clients=[Client(True),Client(),Client()]
            with patch.object(deepseek,"REPORTS",root),patch.object(deepseek,"DeepSeek",side_effect=clients), \
                 patch.object(deepseek,"detach_key",return_value="test"),patch.object(sys,"argv",["entry","--stability"]), \
                 redirect_stdout(io.StringIO()):
                self.assertEqual(deepseek.main(),0)
            batch=root/"stability"/(root/"stability/latest.txt").read_text("ascii")
            summary=json.loads((batch/"results.json").read_bytes())
            self.assertTrue(summary["statistics"]["meets_target"])
            self.assertEqual(summary["statistics"]["final"]["unanimous"],100)
            self.assertEqual(len(summary["runs"]),3)
            for i,run in enumerate(summary["runs"]):
                exp=json.loads((root/run["name"]/"experience.json").read_bytes())
                self.assertEqual(bool(exp["added"]),i==0)
                self.assertEqual(exp["calibration"],exp["project"])
                self.assertTrue(exp["fixed"])
                self.assertEqual(run["input_sha256"],summary["runs"][0]["input_sha256"])
                self.assertEqual(clients[i].attempts,11)
