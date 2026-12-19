"""Flight planning starts with one "Mission & aircraft" step (static/app/03b-booking.js) instead of the Briefing and
Aircraft tabs. Run from the PAC folder: python tests/test_booking_step.py"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app_bundle  # noqa: E402

failures = []
def check(name, cond):
    print(("  ok  " if cond else "  FAIL ") + name)
    if not cond: failures.append(name)

js = app_bundle.plain_source()
check("three planning steps, starting with Mission & aircraft", 'const DTABS = [["book", "Mission & aircraft"], ["load", "Load sheet"], ["plan", "SimBrief & request"]]' in js)
check("the old Briefing and Aircraft panes are gone", "function paneBrief(" not in js and "function paneAircraft(" not in js)
check("drafts saved on an old tab open on the first step", 'draft.tab) ? draft.tab : "book"' in js)
book = js.split("function paneBook(m)")[1].split("\nfunction ")[0]
for part, what in (("bookTypes(m)", "aircraft types with range"), ("airframePicker(m, S.aircraft)", "the tail picker"), ("bookLoad(m)", "a load bar"),
                   ("bookTiming(m)", "timing"), ('id="wxPanel"', "weather"), ('id="econPanel"', "PAC's economics"), ('id="zoneBrief"', "conflict zones"),
                   ("missionCargoBrief(m)", "the cargo story"), ('id="bkMap"', "the range map"), ("travelGuideHTML()", "travel help")):
    check(f"the step keeps {what}", part in book)
check("the radio inputs keep the name the change handlers use", 'name="ac"' in js.split("function bookTypes(m)")[1].split("\nfunction ")[0])
check("types that can't reach the destination are flagged, not hidden", "Too far:" in js and "tooFar" in js)
dossier = js.split("function renderDossier() {")[1].split("\nfunction ")[0]
teardown = dossier.find("S.bkMap = removeMap(S.bkMap)")
check("the map is torn down before the dossier replaces its container", 0 <= teardown < dossier.find("d.innerHTML"))
check("the map is drawn only on the booking step", 'if (tab === "book")' in dossier and "drawBookMap(m)" in dossier.split('if (tab === "book")')[1].split("\n", 1)[0])
check("the range ring copes with rings that enclose a pole", "north || south" in js)
check("the handbook describes three steps", "walks you through three steps" in js)

print("\nBOOKING STEP TESTS PASSED" if not failures else f"\n{len(failures)} FAILED: {failures}")
sys.exit(1 if failures else 0)
