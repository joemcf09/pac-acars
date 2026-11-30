"""Where the time goes when the site builds its start-up data. Run ON THE SERVER (read-only use of the live data):
  cd /home/pac/pac-acars/current && sudo -u pac PAC_DATA_DIR=/home/pac/pac-acars/shared/data PAC_SPEEDUP=0 .venv/bin/python tools/profile_pages.py
It loads the site in this process (no second server is started), opens /api/bootstrap, /api/va/home and
/api/va/board as a visitor and as PAC0001, and prints the time for each and the 12 slowest functions."""
import cProfile, io, os, pstats, sys, time
sys.path.insert(0, os.getcwd())
os.environ.setdefault("PAC_SPEEDUP", "0")
import app as A  # noqa: E402

c = A.app.test_client()
for who in ("visitor", "PAC0001"):
    if who != "visitor":
        with c.session_transaction() as s:
            s["pid"] = who
    for u in ("/api/bootstrap", "/api/va/home", "/api/va/board"):
        c.get(u)                                   # warm up once (first request loads files)
        pr = cProfile.Profile(); t = time.perf_counter()
        pr.enable(); r = c.get(u); pr.disable()
        ms = (time.perf_counter() - t) * 1000
        print(f"\n=== {who} {u}: {r.status_code} in {ms:.0f} ms")
        out = io.StringIO()
        pstats.Stats(pr, stream=out).sort_stats("cumulative").print_stats(40)
        lines = [l for l in out.getvalue().splitlines() if "/pac-acars/" in l or "app.py" in l or ".py:" in l]
        for l in [l for l in lines if "site-packages" not in l and "<frozen" not in l][:12]:
            print("   " + l.strip()[:150])
