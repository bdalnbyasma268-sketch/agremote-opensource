"""Tiny Chrome DevTools Protocol client for the Antigravity IDE window."""
import asyncio, json, threading, time, urllib.request
import websockets

PORT = 9333


_CACHE = {"at": 0.0, "list": None}
_LOCK = threading.Lock()


def targets(fresh=False):
    """The IDE's DevTools targets. Kept for 3 s: the watcher asks several times a second."""
    with _LOCK:
        if not fresh and _CACHE["list"] is not None and time.time() - _CACHE["at"] < 3:
            return _CACHE["list"]
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/list", timeout=3) as r:
            lst = json.load(r)
    except Exception:
        with _LOCK:
            _CACHE["list"] = None
        raise
    with _LOCK:
        _CACHE.update(at=time.time(), list=lst)
    return lst


def forget():
    with _LOCK:
        _CACHE["list"] = None


def main_page():
    ts = targets()
    for t in ts:
        if t["type"] == "page" and "workbench" in t["url"]:
            return t
    return next((t for t in ts if t["type"] == "page"), None)


async def _eval(ws_url, expr):
    async with websockets.connect(ws_url, max_size=50_000_000) as ws:
        await ws.send(json.dumps({"id": 1, "method": "Runtime.evaluate", "params": {
            "expression": expr, "returnByValue": True, "awaitPromise": True}}))
        while True:
            m = json.loads(await ws.recv())
            if m.get("id") == 1:
                res = m.get("result", {})
                if "exceptionDetails" in res:
                    raise RuntimeError(res["exceptionDetails"].get("text", "JS error"))
                return res.get("result", {}).get("value")


def evaluate(expr, target=None):
    t = target or main_page()
    if not t:
        raise RuntimeError("Antigravity not running with debug port")
    try:
        return asyncio.run(_eval(t["webSocketDebuggerUrl"], expr))
    except Exception:
        forget()  # the window may have been reopened: look the targets up again next time
        raise


if __name__ == "__main__":
    import sys
    print(json.dumps(evaluate(sys.argv[1]), ensure_ascii=False, indent=1)[:6000])
