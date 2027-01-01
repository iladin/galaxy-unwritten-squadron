"""The game's AI companion link: one native session or legacy MCP process per pilot."""
import json, os, queue, re, secrets, subprocess, threading, time
from pathlib import Path


def is_game(folder):
    markers = ("Galaxy Unwritten.exe", "gu_modder.exe",
               "GalaxyUnwritten/Binaries/Win64/SpaceFreelancer-Win64-Shipping.exe")
    return any((folder / exe).is_file() for exe in markers)


def find_game():
    """The game's folder, in whichever Steam library it is. None when it is not found."""
    steam = r"C:\Program Files (x86)\Steam"
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            steam = winreg.QueryValueEx(key, "SteamPath")[0]
    except (ImportError, OSError):
        pass
    libraries = [steam]
    try:
        listed = (Path(steam) / "steamapps/libraryfolders.vdf").read_text(encoding="utf-8", errors="replace")
        libraries += [p.replace("\\\\", "\\") for p in re.findall(r'"path"\s+"([^"]+)"', listed)]
    except OSError:
        pass
    for library in libraries:
        folder = Path(library) / "steamapps/common/Galaxy Unwritten"
        if is_game(folder):
            return folder
    return None


def game_version(folder):
    try:
        return re.search(r"Version:\s*(\S+)", (Path(folder) / "BUILD_INFO.txt").read_text(encoding="utf-8-sig", errors="replace"))[1]
    except (OSError, TypeError):
        return None


class LinkError(Exception):
    """The game (or its tool) could not answer; the text says why."""


class Released(LinkError):
    """The seat is no longer ours: the player dismissed or disconnected the companion."""


def legacy_tool(folder):
    if not folder or os.getenv("GU_PILOT_DIR") or (folder / "GalaxyUnwritten/Content/Data/AiPilot/pilot.ps1").is_file():
        return None
    for tool in (folder / "gu_modder.exe", folder.parent / "GUModder/gu_modder.exe"):
        if tool.is_file():
            return tool


def PilotLink(tool=None):
    tool = tool or legacy_tool(find_game())
    return ModderLink(tool) if tool else NativeLink()


def process_running(pid):
    if os.name == "nt":
        from gauge import _kernel
        kernel = _kernel()
        handle = kernel.OpenProcess(0x100000, False, pid)  # SYNCHRONIZE
        if not handle:
            return False
        try:
            import ctypes
            return kernel.WaitForSingleObject(ctypes.c_void_p(handle), 0) == 258  # WAIT_TIMEOUT
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


class NativeLink:
    """Protocol 1 from the game's Data/AiPilot/pilot.ps1. Each pilot polls wait/state every two seconds."""
    def __init__(self):
        self.root = Path(os.getenv("GU_PILOT_DIR") or Path.home() / "Saved Games/Galaxy Unwritten/AiPilot")
        self.token = None

    def ready(self):
        try:
            info = json.loads((self.root / "ready.json").read_text(encoding="utf-8-sig"))
        except FileNotFoundError:
            raise LinkError("Load a save, press P and take a companion on board under AI companions.") from None
        except (ValueError, OSError):
            raise LinkError("Cannot read AiPilot/ready.json. Reopen AI companions in the game.") from None
        if not isinstance(info, dict) or info.get("protocol") != 1:
            raise LinkError("Unsupported AI companion protocol. Check for a Squadron update.")
        pid = info.get("pid")
        if not isinstance(pid, int) or not 0 < pid <= 0x7fffffff or not process_running(pid):
            raise LinkError("The game session has closed. Load your save and reopen AI companions.")
        return pid

    def request(self, command, args, timeout):
        pid = self.ready()
        key = f"{time.time_ns() // 1000000:x}-{secrets.token_hex(4)}"
        request = self.root / "in" / (key + ".json")
        temp = request.with_suffix(".json.tmp")
        answer = self.root / "out" / request.name
        try:
            temp.write_text(json.dumps(dict(id=key, command=command, args=args), ensure_ascii=False), encoding="utf-8")
            temp.replace(request)
            deadline = time.monotonic() + timeout
            check = time.monotonic() + 2
            while True:
                if answer.is_file():
                    try:
                        data = json.loads(answer.read_text(encoding="utf-8-sig"))
                    except PermissionError:
                        time.sleep(0.05)
                    except ValueError:
                        raise LinkError("Unreadable reply from Galaxy Unwritten.") from None
                    else:
                        if not isinstance(data, dict) or "ok" not in data:
                            raise LinkError("Unexpected reply from Galaxy Unwritten.")
                        return data
                now = time.monotonic()
                if now >= check:
                    if self.ready() != pid:
                        raise LinkError("The game restarted. Reconnecting.")
                    check = now + 2
                # An accepted order may still run while a save loads. Never resend it here.
                if now >= deadline:
                    try:
                        request.unlink()
                    except FileNotFoundError:
                        pass  # already accepted
                    else:
                        raise LinkError("The game did not pick up the request. Check whether it is paused or loading.")
                    if command != "order" or now >= deadline + 40:
                        raise LinkError("No reply from the game. Check ship orders before repeating a command.")
                time.sleep(0.05)
        except OSError as error:
            raise LinkError(f"Cannot exchange files in {self.root}. {error}") from None
        finally:
            for path in (temp, request, answer):
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass

    def call(self, tool, **arguments):
        command = {"take_pilot": "take", "release_pilot": "release", "handbook": "help"}.get(tool, tool)
        if command == "take":
            arguments.update(client="Squadron", pid=os.getpid())
        elif command != "pilots":
            if not self.token:
                raise Released("The companion is no longer connected.")
            arguments["token"] = self.token
        if command == "release":
            self.token = None  # close must not send a second release if the game stops responding
        timeout = {"release": 5, "pilots": 5}.get(command, 20)
        if command == "wait":
            timeout = 15 + arguments.get("seconds", 2)
        data = self.request(command, arguments, timeout)
        if data.get("released"):
            self.token = None
            if command != "release":
                raise Released(str(data["released"])[:300])
        if not data["ok"]:
            raise LinkError(str(data.get("error") or "The game refused the request.")[:300])
        if command == "take":
            self.token = data.pop("token", None)
            if not self.token:
                raise LinkError("The game did not return a companion token.")
        return data

    def close(self):
        if self.token:
            try:
                self.call("release_pilot")
            except LinkError:
                pass
            self.token = None


class ModderLink:
    def __init__(self, tool):
        self.proc = subprocess.Popen([tool, "mcp", "pilot"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.answers = queue.Queue()
        self.next_id = 0
        threading.Thread(target=self._read, daemon=True).start()
        try:
            self._request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                         "clientInfo": {"name": "squadron", "version": "0.1"}})
            self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        except LinkError:
            self.close()
            raise

    def _read(self):
        for line in self.proc.stdout:
            try:
                self.answers.put(json.loads(line))
            except ValueError:
                pass
        self.answers.put(None)

    def _send(self, message):
        try:
            self.proc.stdin.write(json.dumps(message).encode() + b"\n")
            self.proc.stdin.flush()
        except OSError:
            raise LinkError("gu_modder has stopped") from None

    def _request(self, method, params, timeout=30):
        self.next_id += 1
        self._send({"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params})
        end = time.monotonic() + timeout
        while True:
            try:
                answer = self.answers.get(timeout=max(0.01, end - time.monotonic()))
            except queue.Empty:
                raise LinkError("The game did not answer in time") from None
            if answer is None:
                raise LinkError("gu_modder has stopped")
            if answer.get("id") == self.next_id:
                if "error" in answer:
                    raise LinkError(answer["error"].get("message", "gu_modder refused the request"))
                return answer["result"]

    def call(self, tool, **arguments):
        result = self._request("tools/call", {"name": tool, "arguments": arguments})
        text = "".join(c.get("text", "") for c in result.get("content", []))
        try:
            data = json.loads(text)
        except ValueError:
            data = {"error": text}
        if "released" in data and tool != "release_pilot":
            raise Released(str(data["released"])[:300])
        if result.get("isError") or data.get("ok") is False:
            raise LinkError(str(data.get("error") or text)[:300])
        return data

    def close(self):
        if self.proc.poll() is None:
            try:
                self.proc.stdin.close()
            except OSError:
                pass
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
