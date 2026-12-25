import csv
import io
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from bot import config, profile_import, timeutil, writer, webapp


class SetupTests(unittest.TestCase):
    def test_timezone_zones(self):
        ny = timeutil.get_tz("America/New_York")
        kol = timeutil.get_tz("Asia/Kolkata")
        self.assertEqual(timeutil.now({"timezone": "America/New_York"}).tzinfo, ny)
        self.assertEqual(timeutil.now({"timezone": "Asia/Kolkata"}).tzinfo, kol)

    def test_genre_settings_replace_defaults(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "settings.json"
            with patch.object(config.paths, "SETTINGS_FILE", p), patch.object(config.paths, "DATA", Path(td)):
                config.save_user_settings({"genres": {"my_topic": {"enabled": True, "name": "My topic", "description": "A custom genre"}}})
                with patch.object(config.paths, "CONFIG_FILE", Path(__file__).resolve().parents[1] / "config.yaml"):
                    cfg = config.load_config()
                self.assertEqual(set(cfg["content"]["all_genres"]), {"my_topic"})

    def test_env_writer_preserves_lines_and_blocks_injection(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / ".env"
            p.write_text("# keep me\nOTHER=ok\nGEMINI_API_KEY=old\n", encoding="utf-8")
            with patch.object(config.paths, "ENV_FILE", p):
                config.write_env_values({"GEMINI_API_KEY": "new_key_123"})
                self.assertEqual(p.read_text(), "# keep me\nOTHER=ok\nGEMINI_API_KEY=new_key_123\n")
                with self.assertRaises(ValueError): config.write_env_values({"GEMINI_API_KEY": "one\nEVIL=yes"})

    def test_zip_import_bom_quotes_multiline_and_zip_slip(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "profile.zip"
            with zipfile.ZipFile(p, "w") as z:
                z.writestr("Profile.csv", "\ufeffFirst Name,Last Name,Headline\nTest,User,Builder\n")
                out = io.StringIO(); w = csv.DictWriter(out, fieldnames=["Date", "ShareLink", "ShareCommentary"]); w.writeheader()
                w.writerow({"Date": "2024-02-02", "ShareLink": "https://x", "ShareCommentary": 'A "quoted" post\nwith a second line'})
                w.writerow({"Date": "2024-02-01", "ShareLink": "", "ShareCommentary": ""})
                z.writestr("Shares.csv", "\ufeff" + out.getvalue())
                z.writestr("../bad.txt", "bad")
            with self.assertRaises(ValueError): profile_import.parse_linkedin_zip(p)
            with zipfile.ZipFile(p, "a") as z: pass
            safe = Path(td) / "safe.zip"
            with zipfile.ZipFile(safe, "w") as z:
                z.writestr("Profile.csv", "\ufeffFirst Name,Last Name,Headline\nTest,User,Builder\n")
                z.writestr("Shares.csv", "\ufeffDate,ShareLink,ShareCommentary\n2024-02-02,https://x,\"A \"\"quoted\"\" post\nwith a second line\"\n2024-02-01,,\n")
            parsed = profile_import.parse_linkedin_zip(safe)
            self.assertEqual(len(parsed["posts"]), 1)
            self.assertIn("second line", parsed["posts"][0]["text"])

    def test_auto_engine_selection(self):
        cfg = {"writer": {"engine": "auto"}}
        with patch.object(writer, "find_claude_cli", return_value=None), patch.object(writer, "env", return_value=None):
            self.assertIsNone(writer.selected_engine(cfg)[0])
        with patch.object(writer, "find_claude_cli", return_value=None), patch.object(writer, "has_gemini_key", return_value=True):
            self.assertEqual(writer.selected_engine(cfg)[0], "gemini")
        with patch.object(writer, "find_claude_cli", return_value=["claude"]):
            self.assertEqual(writer.selected_engine(cfg)[0], "claude_code")

    def test_host_and_origin_checks(self):
        h = object.__new__(webapp.Handler)
        h.server = SimpleNamespace(server_port=8787)
        h.headers = {"Host": "127.0.0.1:8787"}
        self.assertTrue(h._host_ok()); self.assertTrue(h._origin_ok())
        h.headers = {"Host": "evil.example:8787"}
        self.assertFalse(h._host_ok())
        h.headers = {"Host": "localhost:8787", "Origin": "http://evil.example:8787"}
        self.assertFalse(h._origin_ok())


if __name__ == "__main__":
    unittest.main()


class HardeningTests(unittest.TestCase):
    def test_env_rejects_control_and_unicode_line_breaks(self):
        for bad in ("abc EVIL=1", "abc\x00", "has space", 'q"uote', "=start", "a#b"):
            with self.assertRaises(ValueError):
                config.write_env_values({"GEMINI_API_KEY": bad})

    def test_pillar_cleaner_ignores_bools_and_unknown(self):
        self.assertEqual(profile_import.clean_pillars({"funny": True, "story": "2", "x": 3}, ["funny", "story"]), {"story": 2})

    def test_genre_cleaner_accepts_list_and_dedupes(self):
        g = profile_import.clean_genres([{"name": "Ads"}, {"name": "Ads"}, {"name": ""}])
        self.assertEqual(len(g), 2)
