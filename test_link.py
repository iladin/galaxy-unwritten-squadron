"""Exercise the game's file protocol without touching a player's save or running a model."""
import json, os, tempfile, time, unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import link, squadron


class ConnectionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for folder in ("in", "out"):
            (self.root / folder).mkdir()
        env = patch.dict(os.environ, GU_PILOT_DIR=str(self.root))
        env.start()
        self.addCleanup(env.stop)
        self.ready = self.root / "ready.json"
        self.ready.write_text(json.dumps(dict(protocol=1, pid=os.getpid())))
        self.client = link.PilotLink()
        self.pool = ThreadPoolExecutor(1)
        self.addCleanup(self.pool.shutdown)

    def exchange(self, tool, reply, **args):
        running = self.pool.submit(self.client.call, tool, **args)
        end = time.monotonic() + 3
        while not (path := next((self.root / "in").glob("*.json"), None)):
            if running.done():
                running.result()
            self.assertLess(time.monotonic(), end)
            time.sleep(0.01)
        request = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(request["id"], path.stem)
        path.unlink()
        temp = self.root / "reply.tmp"
        temp.write_text(json.dumps(reply), encoding="utf-8-sig")
        temp.replace(self.root / "out" / path.name)
        self.sent = request["command"], request["args"]
        return running.result(timeout=3)

    def test_companion_session(self):
        self.exchange("pilots", dict(ok=True, pilots=[]))
        self.assertEqual(self.sent, ("pilots", {}))
        result = self.exchange("take_pilot", dict(ok=True, token="abc"), pilot="RED")
        self.assertNotIn("token", result)
        self.assertEqual(self.sent, ("take", dict(pilot="RED", client="Squadron", pid=os.getpid())))
        for tool, command, args in [("wait", "wait", dict(seconds=0.2)), ("state", "state", {}),
                                    ("handbook", "help", dict(search="fuel")), ("say", "say", dict(text="prêt")),
                                    ("order", "order", dict(ship=3, order="follow")), ("release_pilot", "release", {})]:
            self.exchange(tool, dict(ok=True), **args)
            self.assertEqual(self.sent, (command, dict(token="abc", **args)))
        self.assertIsNone(self.client.token)
        self.assertFalse(list((self.root / "out").iterdir()))

    def test_release_and_refusal(self):
        with self.assertRaisesRegex(link.LinkError, "already"):
            self.exchange("take_pilot", dict(ok=False, error="already taken"), pilot="RED")
        self.exchange("take_pilot", dict(ok=True, token="abc"), pilot="RED")
        with self.assertRaises(link.Released):
            self.exchange("wait", dict(ok=False, released="dismissed"), seconds=2)
        self.assertIsNone(self.client.token)
        self.client.close()

    def test_missing_stale_and_incompatible_sessions(self):
        self.ready.unlink()
        with self.assertRaisesRegex(link.LinkError, "Load a save"):
            self.client.call("pilots")
        self.ready.write_text('{"protocol":2}')
        with self.assertRaisesRegex(link.LinkError, "protocol"):
            self.client.call("pilots")
        self.ready.write_text('{"protocol":1,"pid":1234}')
        with patch("link.process_running", return_value=False), self.assertRaisesRegex(link.LinkError, "closed"):
            self.client.call("pilots")
        self.assertFalse(list((self.root / "in").iterdir()))

    def test_unread_order_withdrawn(self):
        with self.assertRaisesRegex(link.LinkError, "pick up"):
            self.client.request("order", {}, 0)
        self.assertFalse(list((self.root / "in").iterdir()))

    def test_standard_install_without_modder(self):
        self.assertFalse(link.is_game(self.root))
        (self.root / "Galaxy Unwritten.exe").touch()
        self.assertTrue(link.is_game(self.root))

    def test_legacy_fallback_and_native_preference(self):
        os.environ.pop("GU_PILOT_DIR")
        old = self.root / "gu_modder.exe"
        old.touch()
        with patch("link.find_game", return_value=self.root), patch("link.ModderLink") as legacy:
            link.PilotLink()
            legacy.assert_called_once_with(old)
            script = self.root / "GalaxyUnwritten/Content/Data/AiPilot/pilot.ps1"
            script.parent.mkdir(parents=True)
            script.touch()
            self.assertIsInstance(link.PilotLink(), link.NativeLink)

    def test_only_compatible_unassigned_names(self):
        squad = squadron.Squad(self.root / "settings.json")
        squad.seats = [dict(name="NOVA", free_to_take=True), dict(name="BLUE", free_to_take=True, helper=True),
                       dict(name="GOLD", free_to_take=False)]
        self.assertEqual(squad.crew()[0]["matches"], ["NOVA"])

    def test_benchmark_uses_configured_server(self):
        squad = squadron.Squad(self.root / "settings.json")
        squad.settings["server"] = "custom"
        squad.rows = lambda: [dict(id="model", here=True, file="test.gguf")]
        with patch("squadron.models.installed", return_value={"test.gguf": "path"}), patch("squadron.Engine") as engine, \
                patch("squadron.measure", return_value={}):
            squad.test("model")
            end = time.monotonic() + 3
            while not squad.testing["over"]:
                self.assertLess(time.monotonic(), end)
                time.sleep(0.01)
            self.assertIsNone(squad.testing["error"])
            self.assertEqual(engine.call_args.args[-1], "custom")
