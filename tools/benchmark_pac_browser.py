"""Measure the bundled Pacific website and repeated Live Map polling in Chromium."""
import argparse
from contextlib import contextmanager
import gzip
import json
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

from playwright.sync_api import sync_playwright
from werkzeug.serving import WSGIRequestHandler, make_server


class Quiet(WSGIRequestHandler):
    def log(self, type, message, *args):
        pass


@contextmanager
def website(root, directory):
    sys.path.insert(0, str(root))
    shutil.copyfile(root / "data/runways.json", Path(directory) / "runways.json")
    with patch.dict(os.environ, PAC_DATA_DIR=directory, PAC_STAGING="1", PAC_SPEEDUP="1"):
        import app
        client = app.app.test_client()
        assert client.post("/api/auth/setup", json={"password": "PAC synthetic browser benchmark 243"}).status_code == 200
        assert client.post("/api/settings", json={"public_live_map": True}).status_code == 200
        server = make_server("127.0.0.1", 0, app.app, threaded=True, request_handler=Quiet)
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()
            server.server_close()


def read_metrics(cdp):
    keys = ("Nodes", "JSHeapUsedSize", "TaskDuration", "LayoutCount", "RecalcStyleCount")
    return {row["name"]: row["value"] for row in cdp.send("Performance.getMetrics")["metrics"] if row["name"] in keys}


def sample(browser, url, width, height, throttle):
    with browser.new_context(base_url=url, viewport={"width": width, "height": height}) as context:
        context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url + "/") else route.abort())
        context.add_init_script("localStorage.setItem('pac-consent','1')")
        assert context.request.post("/api/auth/login", data={"pilot_id": "PAC0001",
                        "password": "PAC synthetic browser benchmark 243"}).ok
        page = context.new_page()
        cdp = context.new_cdp_session(page)
        cdp.send("Performance.enable")
        cdp.send("Emulation.setCPUThrottlingRate", {"rate": throttle})
        seen = []
        page.on("request", lambda req: seen.append(req.url.split(url, 1)[-1].split("?", 1)[0]))
        page.goto("/#live")
        page.wait_for_function("S.live?.parkedAt && !S.live.parkedBusy", timeout=60000)
        initial = page.evaluate("""() => Object.fromEntries(
            ['domContentLoadedEventEnd', 'loadEventEnd'].map(key => [key, performance.getEntriesByType('navigation')[0][key]]))""")
        first = read_metrics(cdp)
        metric = page.evaluate("""async () => {
            clearInterval(S.liveTimer);
            const render = pacParkedRender;
            let renders = 0, renderMs = 0;
            pacParkedRender = () => {
                renders++;
                const tick = performance.now();
                render();
                renderMs += performance.now()-tick;
            };
            const start = performance.now();
            try {
                for (let i = 0; i < 10; i++) await pollLive();
                return {renders, renderMs, elapsedMs: performance.now()-start};
            } finally {
                pacParkedRender = render;
            }
        }""")
        after = read_metrics(cdp)
        return {"viewport": [width, height], "cpu_throttle": throttle, "initial_ms": initial,
                "ten_polls": metric, "initial_tab_metrics": first, "post_poll_tab_metrics": after,
                "local_requests": sum(path.startswith("/") for path in seen)}


def assets(root):
    from app_bundle import source

    files = {"app.js": source()[0].encode()}
    for path in sorted((root / "static").glob("*.css")):
        files[path.name] = path.read_bytes()
    return {name: {"bytes": len(data), "gzip_bytes": len(gzip.compress(data, mtime=0))}
            for name, data in files.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    root = args.checkout.resolve()
    with TemporaryDirectory(prefix="pac-opt-browser-") as folder, website(root, folder) as url, sync_playwright() as pw:
        with pw.chromium.launch() as browser:
            result = {"chromium": browser.version, "assets": assets(root),
                      "desktop": sample(browser, url, 1366, 900, 1),
                      "mobile": sample(browser, url, 390, 844, 4)}
    args.output.write_text(json.dumps(result, indent=2)+"\n")


if __name__ == "__main__":
    main()
