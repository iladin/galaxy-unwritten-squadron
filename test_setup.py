"""Roster and scenario setup without touching the Steam installation or player settings."""
import json, os, tempfile, unittest
from pathlib import Path
from unittest.mock import patch

import spaceceo, squadron


class SetupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.squad = squadron.Squad(self.root / "settings.json")
        self.squad.folder = self.root
        (self.root / "GalaxyUnwritten").mkdir()
        self.target = self.root / "GalaxyUnwritten/Mods/SpaceCEO"

    def test_install_and_detect_selection(self):
        with patch.dict(os.environ, LOCALAPPDATA=str(self.root)):
            self.assertEqual(spaceceo.status(self.root)["state"], "available")
            self.assertEqual(spaceceo.install(self.root)["state"], "installed")
            for source in spaceceo.SOURCE.rglob("*"):
                if source.is_file():
                    self.assertEqual(source.read_bytes(), (self.target / source.relative_to(spaceceo.SOURCE)).read_bytes())
            profile = self.root / "GalaxyUnwritten/Saved/Mods/profile.json"
            profile.parent.mkdir(parents=True)
            profile.write_text(json.dumps({"scenario": "iladin.spaceceo"}))
            self.assertTrue(spaceceo.status(self.root)["selected"])
            script = self.target / "Scripts/main.lua"
            script.write_text("custom")
            spaceceo.install(self.root)
            self.assertEqual(script.read_text(), "custom")

    def test_install_never_replaces_unrelated_folder(self):
        self.target.mkdir(parents=True)
        marker = self.target / "file.txt"
        marker.write_text("keep")
        with self.assertRaises(ValueError):
            spaceceo.install(self.root)
        self.assertEqual(marker.read_text(), "keep")
        self.assertEqual(spaceceo.status(None)["state"], "missing_game")

    def test_incomplete_copy_is_never_published(self):
        with patch("spaceceo.shutil.copytree", side_effect=OSError("full disk")), self.assertRaises(OSError):
            spaceceo.install(self.root)
        self.assertFalse(self.target.exists())

    def test_preset_keeps_custom_pilots_and_is_repeatable(self):
        s = self.squad
        s.change({"pilots": [dict(name="ODILE", role="missions", instructions="Stay calm", model="mine")]})
        s.seats = [dict(name="BLUE", free_to_take=True), dict(name="NOVA", helper=True, free_to_take=True)]
        preview = s.ceo_plan()["add"]
        self.assertEqual(preview, [dict(name="BLUE", role="wingman")])
        s.add_pilots(dict(preset="ceo", preview=preview))
        self.assertEqual(s.ceo_plan()["add"], [])
        self.assertEqual(s.add_pilots(dict(preset="ceo", preview=[])), {"added": []})
        saved = json.loads(s.path.read_text())["pilots"]
        self.assertEqual(len(saved), 2)
        self.assertEqual((saved[0]["instructions"], saved[0]["model"]), ("Stay calm", "mine"))

    def test_two_pilot_preset_and_stale_preview(self):
        s = self.squad
        s.change({"pilots": []})
        preview = s.ceo_plan()["add"]
        self.assertEqual([p["name"] for p in preview], ["ODILE", "RED"])
        s.seats = [dict(name="GREEN", free_to_take=True)]
        with self.assertRaises(ValueError):
            s.add_pilots(dict(preset="ceo", preview=preview))
        self.assertEqual(s.settings["pilots"], [])
        s.add_pilots(dict(preset="ceo", preview=s.ceo_plan()["add"]))
        self.assertEqual([p["role"] for p in s.settings["pilots"]], ["missions", "wingman"])

    def test_no_silent_replacement_or_truncation(self):
        s = self.squad
        s.add_pilots(dict(name="odile", role="guard"))
        self.assertIn("problem", s.ceo_plan())
        with self.assertRaises(ValueError):
            s.add_pilots(dict(name="Red", role="miner"))
        for _ in range(6):
            s.add_pilots(dict(role="wingman"))
        with self.assertRaises(ValueError):
            s.add_pilots(dict(role="guard"))
        self.assertEqual(len(s.settings["pilots"]), 8)

    def test_only_free_compatible_seats(self):
        s = self.squad
        s.seats = [dict(name="BLUE", free_to_take=False), dict(name="GUIDE", helper=True, free_to_take=True)]
        self.assertEqual(s.next_name(), "GREEN")
        for name in ("BLUE", "GUIDE"):
            with self.assertRaises(ValueError):
                s.add_pilots(dict(name=name, role="wingman", seat=True))
        s.add_pilots(dict(name="GUIDE", role="helper", seat=True))
        self.assertEqual(s.available_seats(), [])

    def test_off_duty_releases_only_one_pilot(self):
        s = self.squad
        s.add_pilots(dict(name="BLUE", role="guard"))
        with patch("squadron.Pilot") as pilot:
            from unittest.mock import Mock
            pilot.side_effect = lambda setup, *_: Mock(setup=setup)
            s.flying = True
            s.line_up()
            red, blue = s.pilots["RED"], s.pilots["BLUE"]
            crew = s.settings["pilots"]
            s.change({"pilots": [dict(crew[0], enabled=False), crew[1]]})
            red.stop.set.assert_called_once()
            blue.stop.set.assert_not_called()
            self.assertEqual(s.pilots, {"BLUE": blue})
            self.assertFalse(json.loads(s.path.read_text())["pilots"][0]["enabled"])
