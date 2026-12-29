"""Synthetic FSBuild records, terminal procedures and airport reference inspection."""
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from nav_import import build
from nav_reference import open_reference, resolve
from nav_store import Store
from test_nav_reference import declaration

HEADER = ";AIRAC Cycle : 2613 (24/DEC/2026 - 20/JAN/2027) - Ver.1"


def package(root):
    root.mkdir()
    def put(name,text):
        (root/name).write_text(text+"\n",encoding="ascii")
    def data(name,*records):
        put(name,HEADER+"\n"+"\n".join(records))
    put("cycle(1).json",json.dumps(dict(cycle="2613",revision="1",
        validityPeriod="2026-12-24/2027-01-20",provider="PAC TEST ONLY",manufacturerLong="PAC")))
    put("cycle_info(1).txt","AIRAC cycle: 2613\nVersion: 1\nValid (from/to): 24/DEC/2026 - 20/JAN/2027\nSynthetic test license.")
    put("change-log(1).txt","2026-12-14 - FSBuild 2.4.1 - Revision 1 - First release of AIRAC cycle 2613.")
    data("apts.txt","KCVG Test_CVG 800 39 -85 10_8500_39.0_-85.0_101_---",
         "KLAX Test_LAX 100 34 -118 24_9000_34.0_-118.0_242_---")
    def fix(ident,lat,lon):
        return f"{ident:10}{ident:40}{lat:<13.6f}{lon:<14.6f}USA"
    data("ints.txt",fix("PACAA",40,-88),fix("PACAB",41,-92),fix("PACAC",38,-98),fix("PACAA",10,100))
    data("navs.txt",f"{'PACV':10}{'SYNTHETIC NAVAID':40}{40:<13.6f}{-89:<14.6f}VOR 113.45 USA")
    data("awys.txt","J901 0001 PACAA 40 -88 H F","J901 0002 PACAB 41 -92 H F","J901 0003 PACAC 38 -98 H F",
         "J901 0005 PACAA 10 100 H F")
    def leg(name,ident,lat,lon,runway="---",directive=""):
        return f"{name:15}{ident:6}{directive:15}{'10000+':9}{runway:13}{str(lat):12}{str(lon):12}"
    data("sids.txt","[KCVG]","T    TEST1        TEST1        10",
         leg("TEST1","PACAA","40.000000","-88.000000","10"),
         leg("TEST1.BRIDG","PACAB","41.000000","-92.000000"),
         "T    TEST2        TEST2        10",
         leg("TEST2","","---","---","10","/H100/UA"),leg("TEST2","PACAA","40.000000","-88.000000","10"))
    data("stars.txt","[KLAX]","T    WEST1        WEST1        24",leg("WEST1","PACAC","38.000000","-98.000000","24"))
    data("apps.txt","[KLAX]",f"{'24':5}{'TEST':5}{'PACAC':6}{'':16}{'IAF':7}{'2500+':7}{'38.000000':12}{'-98.000000':12}PACAC")
    data("aptcomms.txt",f"{'KLAX':5}{'TWR':4}{'121.90':8}{'':4}{'34.000000':11}{'-118.000000':12}0")
    data("msa.txt","KLAX P 180 24 25 360 28")
    return root


def test_fsbuild_import_terminal_and_coverage(tmp_path):
    folder = package(tmp_path/"source")
    data = declaration("fsbuild",rights_reference="Synthetic fixture author")
    output = tmp_path/"reference.db"
    meta=build(output,[(folder,data)])
    assert meta["cycle"]=="2613" and meta["sources"][0]["valid_through"]=="2027-01-20"
    assert meta["sources"][0]["revision"]=="1"
    assert [meta["report"][k] for k in ("airports","runways","sids","stars","approaches","communications","msa_sectors")] == [2,2,2,1,1,1,2]
    origin=dict(icao="KCVG",lat=39,lon=-85)
    dest=dict(icao="KLAX",lat=34,lon=-118)
    with open_reference(output) as ref:
        assert len(ref.exact("PACAA"))==2
        assert ref.airway_autocomplete("J9")==["J901"]
        assert ref.airport_reference("KLAX")["communications"][0]["frequency_mhz"]==121.9
        assert ref.procedures("KLAX","APP","TEST",exact=True)[0]["runway"]=="24"
        there=resolve(ref,"KCVG TEST1 J901 WEST1 KLAX",origin,dest)
        assert not there["complete"]
        candidate=there["elements"][0]["candidates"][0 if there["elements"][0]["candidates"][0]["transition"]=="" else 1]
        chosen=resolve(ref,"TEST1 J901 WEST1",origin,dest,selections={"0":candidate["id"]})
        assert chosen["complete"],chosen["elements"]
        assert [p["ident"] for p in chosen["fixes"]] == ["PACAA","PACAB","PACAC"]
        assert resolve(ref,"TEST1.BRIDG PACAC/N0470F350 WEST1",origin,dest)["complete"]
        partial=resolve(ref,"TEST2 PACAB",origin,dest)
        assert partial["partial"] and not partial["complete"]
        with pytest.raises(ValueError):
            ref.expand("J901",ref.exact("PACAC")[0]["id"],ref.exact("PACAA")[0]["id"])
    assert (folder/"cycle(1).json").exists()
    minimal = build(tmp_path/"format-only.db",[(folder,{"format":"fsbuild"})])
    assert minimal["name"] == "PAC TEST ONLY · AIRAC 2613 rev 1"
    assert minimal["sources"][0]["reuse_confirmed"] is False
    with (folder/"awys.txt").open("r+") as stream:
        value=stream.read().replace("Cycle : 2613","Cycle : 2513")
        stream.seek(0);stream.write(value);stream.truncate()
    with pytest.raises(ValueError,match="inconsistent AIRAC"):
        build(tmp_path/"bad-cycle.db",[(folder,data)])


def test_inactive_delete_preserves_pinned_versions(tmp_path):
    folder=package(tmp_path/"source")
    store=Store(tmp_path/"store")
    data=declaration("fsbuild",rights_reference="Synthetic fixture author")
    for revision in (0,2,4):
        store.stage([(folder,data)],"PAC0001",revision)
        state=store.status()
        store.change("activate","PAC0001",state["revision"],state["staged"]["id"])
    state=store.status()
    with pytest.raises(ValueError,match="inactive"):
        store.delete_inactive("PAC0001",state["revision"],state["previous"]["id"])
    key,=state["inactive"]
    store.delete_inactive("PAC0001",state["revision"],key)
    updated=store.status()
    assert updated["inactive"]==[] and updated["audit"][0]["action"]=="delete"
    assert updated["active"]["id"]==state["active"]["id"]


@pytest.mark.parametrize("origin,dest,route",[
    ("VHHH","PANC","40N150E DCT 52N175E DCT 55N170W"),
    ("ZSPD","PANC","42N155E DCT 56N179E DCT 60N170W"),
    ("PANC","KCVG","62N140W DCT 54N110W DCT 43N090W"),
    ("VHHH","EDDP","33N090E DCT 44N070E DCT 50N020E"),
    ("LIMC","HAAB","36N020E DCT 22N032E DCT 13N037E"),
    ("KMIA","SCEL","18N078W DCT 05N079W DCT 20S074W"),
    ("EDDP","KCVG","55N020W DCT 57N040W DCT 49N065W"),
    ("OMDW","VHHH","23N060E DCT 20N085E DCT 22N105E"),
    ("VHHH","YSSY","12N123E DCT 08S140E DCT 24S152E"),
    ("PANC","EDDP","80N135W DCT 87N005E DCT 69N020E"),
])
def test_simulation_corridor_coordinate_syntax(tmp_path,origin,dest,route):
    airports = json.loads((Path(__file__).resolve().parents[1]/"data"/"airports.json").read_text())
    airport_rows = {row[0]:dict(zip(airports["fields"],row)) for row in airports["rows"] if row[0] in (origin,dest)}
    output = tmp_path/"reference.db"
    build(output,[(package(tmp_path/"source"),declaration("fsbuild",rights_reference="Synthetic test fixture"))])
    with open_reference(output) as reference:
        result = resolve(reference,f"{origin} {route} {dest}",airport_rows[origin],airport_rows[dest])
        assert result["complete"] and len(result["fixes"]) == 3
        assert all(point["kind"] == "COORDINATE" for point in result["fixes"])
        incomplete = resolve(reference,route+" ZZZZZZZZ",airport_rows[origin],airport_rows[dest])
        assert not incomplete["complete"]
