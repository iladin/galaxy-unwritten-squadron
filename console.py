"""Windows ends a program when its window is closed; this holds that for a moment so that the pilots can leave the game."""
import ctypes, os, threading


def on_close(stop, over):
    """stop() is called when the window closes, then Windows waits for `over`, 4 seconds at most. Keep the result."""
    if os.name != "nt":
        return None

    @ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)
    def handler(kind):
        if kind == 0:  # Ctrl+C: Python's own way
            return 0
        threading.Thread(target=stop, daemon=True).start()
        over.wait(4)
        return 0
    ctypes.windll.kernel32.SetConsoleCtrlHandler(None, 0)  # some shells start programs deaf to Ctrl+C
    ctypes.windll.kernel32.SetConsoleCtrlHandler(handler, 1)
    return handler
