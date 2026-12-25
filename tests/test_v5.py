"""V5 regression checks. Run with LI_BOT_ROOT set to an isolated project copy."""
from __future__ import annotations

import os
import tempfile
import unittest
import sys
from datetime import date
from pathlib import Path
from unittest.mock import patch

ROOT = Path(os.environ["LI_BOT_ROOT"])
os.environ["LI_BOT_ROOT"] = str(ROOT)
sys.path.insert(0, str(ROOT))

from bot import ai_image, core, improve, second_opinion, special_days, store


class V5Tests(unittest.TestCase):
    def test_signature_stays_in_bottom_right(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "image.png"
            Image.new("RGB", (1080, 1350), "#777777").save(path)
            ai_image.add_signature(path, {"profile": {"name": "Test User"}, "images": {"signature": True}})
            image = Image.open(path).convert("RGB")
            self.assertEqual(image.size, (1080, 1350))
            # poster style: the name sits in a thin footer strip at the bottom right, never over the poster text
            footer = image.crop((760, 1312, 1080, 1350))
            self.assertTrue(any(px != (119, 119, 119) for px in footer.getdata()))
            self.assertTrue(all(px == (119, 119, 119) for px in image.crop((0, 0, 1080, 1290)).getdata()))

    def test_second_opinion_falls_through(self):
        cfg = {"quality": {"second_opinion": ["gemini", "codex"]}}
        response = {"hook_score": 8, "human_score": 9, "overall": 8, "better_hooks": ["A better hook"], "must_fix": []}
        with patch.object(second_opinion, "_gemini", side_effect=RuntimeError("offline")), patch.object(second_opinion, "_cli", return_value=response), patch.object(second_opinion.shutil, "which", return_value="codex"):
            got = second_opinion.review_post(cfg, "post", {}, None)
        self.assertEqual(got["engine"], "codex")

    def test_noisy_json_cli_parse(self):
        self.assertEqual(second_opinion.parse_json('thinking {"wrong":1}\nanswer: {"right":2}', last=True), {"right": 2})

    def test_merge_dedupe_writes_sections(self):
        merged = improve.merge_answers([{"rules": [{"rule": "Use specific hooks", "evidence": "A", "confidence": "low"}], "hook_patterns_that_work": ["Numbers"], "avoid": ["jargon"]},
                                        {"rules": [{"rule": "Use   specific hooks", "evidence": "B", "confidence": "high"}], "hook_patterns_that_work": ["Numbers"], "avoid": ["jargon"]}])
        self.assertEqual(len(merged["rules"]), 1)
        self.assertEqual(merged["rules"][0]["confidence"], "high")
        self.assertEqual(set(merged), {"rules", "hook_patterns_that_work", "avoid"})

    def test_improve_writes_markdown_sections(self):
        answer = {"rules": [{"rule": "Use a rupee hook", "evidence": "Top post", "confidence": "medium"}],
                  "hook_patterns_that_work": ["Rupee numbers"], "avoid": ["Generic openings"]}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.object(improve.paths, "MEMORY", root), patch.object(improve.paths, "ARCHIVE", root / "archive"), \
                 patch.object(improve, "_analyse", return_value=answer):
                message = improve.run_weekly({"quality": {"second_opinion": ["gemini", "codex"]}})
            result = (root / "improvements.md").read_text(encoding="utf-8")
            self.assertIn("Self-review:", message)
            for heading in ("## Rules for next week", "## Hook patterns that work", "## Avoid"):
                self.assertIn(heading, result)

    def test_special_days_filters_date(self):
        path = special_days.FILE
        old = path.read_bytes() if path.exists() else None
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('days:\n  - date: "2026-12-25"\n    name: Christmas\n    kind: global\n    verified: true\n  - date: "2027-01-01"\n    name: New Year\n    kind: global\n    verified: true\n', encoding="utf-8")
            self.assertEqual([x["name"] for x in special_days.upcoming({}, date(2026, 12, 25), 1)], ["Christmas"])
        finally:
            if old is None: path.unlink(missing_ok=True)
            else: path.write_bytes(old)

    def test_festival_ignored_by_week_load(self):
        d = store.Draft(path=Path("dummy.md"), meta={"id": "festival", "date": "2026-12-22", "pillar": "festival"}, text="hi")
        with patch.object(store, "list_drafts", return_value=[d]), patch.object(store, "load_history", return_value=[]), patch.object(core, "published_in_week", return_value=0):
            self.assertEqual(core.week_load(date(2026, 12, 22)), 0)


if __name__ == "__main__":
    unittest.main()
