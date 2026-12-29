"""Navigation imports, permissions, route review and version retention."""
from concurrent.futures import ThreadPoolExecutor
import gzip
from io import BytesIO
import json
from pathlib import Path
import sys
from zipfile import ZipFile

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nav_import import build
from nav_reference import geometry, oceanic, open_reference, resolve
from nav_store import Store, package


def declaration(fmt="pac-csv", name="Fixture", **fields):
    return dict(dict(name=name, source=name, version="fixture-1", license="Staff-authored test fixture",
                     format=fmt, reuse_confirmed=True), **fields)


def fixture_files(root, offset=0):
    root.mkdir(exist_ok=True)
    (root / "waypoints.csv").write_text(
        "key,ident,lat,lon,scope,region\n"
        f"a,ALPHA,43,{-89+offset},enroute,K1\n"
        "b,BRAVO,44,-93,enroute,K1\n"
        "c,CHARL,45,-100,enroute,K1\n"
        "d,ALPHA,12,120,enroute,RP\n"
        "e,ECHO,46,-101,enroute,K1\n"
        "f,FIXLO,43,-90,enroute,K1\n")
    (root / "navaids.csv").write_text(
        "key,ident,lat,lon,scope,region,type,frequency_khz\nn,NVA,43,-90,enroute,K1,VOR,115500\n")
    (root / "airway_segments.csv").write_text(
        "airway,from_key,to_key,direction,band,bottom_ft,top_ft\n"
        "J10,a,b,F,2,18000,45000\nJ10,b,c,F,2,18000,45000\n"
        "J10,e,f,N,2,18000,45000\nV1,a,f,N,1,2000,18000\n")
    return root


def zip_files(root):
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        for path in root.iterdir():
            archive.write(path, path.name)
    output.seek(0)
    return output


def test_normalized_geometry_and_controls(tmp_path):
    source = fixture_files(tmp_path / "records")
    db = tmp_path / "nav.db"
    build(db,[(source,declaration())])
    origin = dict(icao="KCVG",lat=39.05,lon=-84.66)
    destination = dict(icao="KLAX",lat=33.94,lon=-118.40)
    with open_reference(db) as nav:
        alpha, remote = nav.exact("alpha")
        assert len(nav.autocomplete("AL")) == 2
        assert nav.exact("ALPHA","RP") == [remote]
        assert nav.exact("NVA",kind="VOR")[0]["frequency"] == 115500
        outcome = resolve(nav,"KCVG NVA DCT ALPHA J10 CHARL KLAX",origin,destination)
        assert outcome["complete"] and [p["ident"] for p in outcome["fixes"]] == ["NVA","ALPHA","BRAVO","CHARL"]
        ambiguous = resolve(nav,"ALPHA DCT CHARL",origin,destination)
        assert not ambiguous["complete"] and ambiguous["elements"][0]["candidates"][0] == alpha
        chosen = resolve(nav,"ALPHA DCT CHARL",origin,destination,selections={"0":alpha["id"]})
        assert chosen["complete"]
        reverse = resolve(nav,"CHARL J10 ALPHA",destination,origin)
        assert not reverse["complete"]
        assert not resolve(nav,"ALPHA J10 ECHO",origin,destination,selections={"0":alpha["id"]})["complete"]
        assert resolve(nav,"XXXX DCT CHARL",origin,destination,manual={"0":[43,-92]})["complete"]
        assert resolve(nav,"ZZZZZ2 CHARL",origin,destination)["elements"][0]["kind"] == "procedure"
        assert len(nav.viewport_airways(41,-102,46,-88,2)) == 3
        assert len(nav.viewport_airways(41,-102,46,-88,1)) == 1
        assert nav.region_points(42,-91,44,-89,"navaid")[0]["ident"] == "NVA"
    assert oceanic("5230N02030W") == (52.5,-20.5)
    assert oceanic("52N020W") == (52,-20)
    assert oceanic("50N70") == (50,-170)
    assert oceanic("H5250") == (52.5,-50)
    with pytest.raises(ValueError):
        oceanic("5260N02060W")
    real = geometry(dict(icao="AAA",lat=52,lon=179),dict(icao="BBB",lat=52,lon=-179),[])
    assert 70 < real["distance_nm"] < 80


@pytest.mark.parametrize("fix_version,nav_version", [(600,810),(1100,1100),(1101,1150),(1200,1200)])
def test_xplane(tmp_path, fix_version, nav_version):
    modern = fix_version >= 1100
    if modern:
        fix = "43 -90 ALPHA ENRT K1"
        if fix_version >= 1101:
            fix += " 4530263"
        if fix_version == 1200:
            fix += " ALPHA TEST POINT"
        records = {"fix":(fix_version,fix),
                   "nav":(nav_version,"3 45 -92 20 11560 130 0.0 NVX ENRT K1 TEST VOR/DME"),
                   "awy":(1100,"ALPHA K1 11 NVX K1 3 F 2 180 450 J74")}
    else:
        records = {"fix":(600,"43 -90 ALPHA"),"nav":(810,"3 45 -92 20 11560 130 0.0 NVX TEST VOR"),
                   "awy":(640,"ALPHA 43 -90 NVX 45 -92 2 180 450 J74")}
    for name, (version,line) in records.items():
        with gzip.open(tmp_path / f"earth_{name}.dat.gz","wt") as output:
            output.write(f"I\n{version} Version - data cycle 2613, build 20261224\n\n{line}\n99\n")
    db = tmp_path / "nav.db"
    meta = build(db,[(tmp_path,declaration("xplane"))])
    assert meta["cycle"] == "2613"
    with open_reference(db) as nav:
        a, b = nav.exact("ALPHA")[0], nav.exact("NVX")[0]
        assert nav.expand("J74",a["id"],b["id"])[1]["ident"] == "NVX"
        if modern:
            assert a["region"] == "K1"
            with pytest.raises(ValueError):
                nav.expand("J74",b["id"],a["id"])
    with gzip.open(tmp_path / "earth_awy.dat.gz","wt") as output:
        output.write(f"I\n{records['awy'][0]} Version - data cycle 2513\n{records['awy'][1]}\n99\n")
    with pytest.raises(ValueError,match="cycle"):
        build(tmp_path / "wrong-cycle.db",[(tmp_path,declaration("xplane"))])


def test_ourairports_and_nasr(tmp_path):
    our = tmp_path / "our"
    our.mkdir()
    (our / "navaids.csv").write_text("id,ident,type,latitude_deg,longitude_deg,name,frequency_khz,iso_country,usageType\n"
                                      "1,NVA,VOR-DME,44,-91,Example,115200,US,BOTH\n")
    faa = tmp_path / "faa"
    faa.mkdir()
    (faa / "FIX_BASE.csv").write_text("EFF_DATE,FIX_ID,LAT_DECIMAL,LONG_DECIMAL,ICAO_REGION_CODE,CHARTS,FIX_USE_CODE\n"
                                       "2026/12/24,ALPHA,43,-90,K1,ENROUTE,WP\n2026/12/24,BRAVO,44,-91,K1,ENROUTE,WP\n")
    (faa / "NAV_BASE.csv").write_text("EFF_DATE,NAV_ID,NAV_TYPE,LAT_DECIMAL,LONG_DECIMAL,HIGH_ALT_ARTCC_ID,NAV_STATUS,FREQ,NAME\n"
                                       "2026/12/24,NVB,VOR,42,-90,ZAU,OPERATIONAL IFR,115.2,Example\n")
    (faa / "AWY_BASE.csv").write_text("EFF_DATE,AWY_ID,AWY_LOCATION,REGULATORY,AWY_DESIGNATION\n2026/12/24,J74,C,N,J\n")
    (faa / "AWY_SEG_ALT.csv").write_text("EFF_DATE,AWY_ID,AWY_LOCATION,REGULATORY,POINT_SEQ,FROM_POINT,FROM_PT_TYPE,ICAO_REGION_CODE,"
                                         "TO_POINT,AWY_SEG_GAP_FLAG,MIN_ENROUTE_ALT,MIN_ENROUTE_ALT_DIR,MAX_AUTH_ALT\n"
                                         "2026/12/24,J74,C,N,10,ALPHA,WP,K1,BRAVO,N,18000,,45000\n"
                                         "2026/12/24,J74,C,N,20,BRAVO,WP,K1,,N,,,\n")
    db = tmp_path / "mix.db"
    meta = build(db, [(our,declaration("ourairports","OurAirports",cycle="2612")),
                      (faa,declaration("nasr","FAA"))])
    assert meta["mixed"] and not meta["cycle"] and meta["sources"][1]["effective_date"] == "2026-12-24"
    with open_reference(db) as nav:
        assert nav.exact("NVA")[0]["kind"] == "VOR/DME"
        assert nav.exact("NVB")[0]["frequency"] == 115200
        assert nav.airway("J74")[0]["bottom"] == 18000


def test_atomic_rollback_and_import_validation(tmp_path):
    source = fixture_files(tmp_path / "records")
    store = Store(tmp_path / "navigation")
    store.stage([(source,declaration())],"PAC0001",0)
    state = store.status()
    first = state["staged"]["id"]
    store.change("activate","PAC0001",state["revision"],first)
    with store.active() as (active, reader):
        assert active == first
        fixture_files(source, offset=1)
        store.stage([(source,declaration(version="fixture-2"))],"PAC0001",2)
        second = store.status()["staged"]["id"]
        def activate():
            try:
                store.change("activate","PAC0001",3,second)
                return True
            except ValueError:
                return False
        with ThreadPoolExecutor(2) as executor:
            assert sorted(executor.map(lambda _:activate(),range(2))) == [False,True]
        assert reader.exact("ALPHA","K1")[0]["lon"] == -89
        with store.active() as (active, updated):
            assert active == second and updated.exact("ALPHA","K1")[0]["lon"] == -88
    (source/"waypoints.csv").write_text("key,ident,lat,lon,scope,region\na,A,91,0,enroute,K1\n")
    with pytest.raises(ValueError):
        store.stage([(source,declaration())],"PAC0001",4)
    store.change("rollback","PAC0001",4,first)
    assert len(store.status()["audit"]) == 5
    assert store.status()["active"]["id"] == first
    with pytest.raises(ValueError):
        store.change("rollback","PAC0001",4,second)
    clean = tmp_path / "clean"
    clean.mkdir()
    package(zip_files(source),clean)
    assert (clean / "waypoints.csv").is_file()
    with pytest.raises(ValueError,match="supported navigation data format"):
        build(tmp_path / "bad.db",[(source,{"format":"invalid"})])


def test_otto_reference_review(tmp_path):
    from test_soc_operations import setup
    from test_soc_rotations import isolated
    isolated_data = tmp_path / "site"
    isolated_data.mkdir()
    site = isolated(isolated_data)
    staff, *_ = setup(site)
    path = "/api/staff/otto/navigation"
    routing = "/api/staff/otto/routings"
    scope = staff.get("/api/staff/otto").get_json()["confirmation"]
    headers = {"X-Otto-Confirmation":scope}
    assert site.app.test_client().get(path).status_code in (401, 403)
    assert site.app.test_client().post(path,json={"confirmed":True},headers=headers).status_code in (401, 403)
    source = fixture_files(tmp_path/"records")
    staged = staff.post(path, headers=headers, data={"sources":json.dumps([declaration()]),"revision":"0",
                                                   "0":(zip_files(source),"fixture.zip")})
    assert staged.status_code == 200, staged.get_json()
    value = staged.get_json()
    from otto_fixtures import otto_accounts
    from test_soc_operations import PASSWORD
    accounts = otto_accounts(site,PASSWORD)
    ceo = site.app.test_client()
    assert ceo.post("/api/auth/login",json={"pilot_id":accounts["ceo"],"password":PASSWORD}).status_code == 200
    ceo_headers = {"X-Otto-Confirmation":ceo.get("/api/staff/otto").get_json()["confirmation"]}
    scoped = site.app.test_client()
    assert scoped.post("/api/auth/login",json={"pilot_id":accounts["dispatcher"],"password":PASSWORD}).status_code == 200
    assert scoped.get(path).get_json()["can_manage"] is False
    scoped_headers = {"X-Otto-Confirmation":scoped.get("/api/staff/otto").get_json()["confirmation"]}
    assert scoped.post(path,headers=scoped_headers,json={"action":"activate","confirmed":True}).status_code == 403
    result = ceo.post(path, headers=ceo_headers, json={"action":"activate","confirmed":True,
                        "revision":value["revision"],"id":value["staged"]["id"]})
    assert result.status_code == 200,result.get_json()
    data = dict(origin="KCVG", destination="KLAX", name="Reference route", route_string="ALPHA J10 CHARL")
    response = staff.post(routing, headers=headers, json=dict(data,action="resolve"))
    assert response.status_code == 200,response.get_json()
    resolved = response.get_json()
    assert resolved["complete"]
    data["dataset"] = resolved["dataset"]["id"]
    assert staff.post(routing,headers=headers,json=dict(data,action="save")).status_code == 409
    result = staff.post(routing,headers=headers,json=dict(data,action="preview"))
    assert result.status_code == 200,result.get_json()
    data["validation"] = result.get_json()["validation"]
    assert staff.post(routing,headers=headers,json=dict(data,action="save",name="changed")).status_code == 409
    result = staff.post(routing,headers=headers,json=dict(data,action="save"))
    assert result.status_code == 200,result.get_json()
    saved = staff.get(routing + "?id=" + result.get_json()["id"]).get_json()
    assert saved["routing"]["data"]["source"] == "PAC Navigation Reference"
    assert saved["routing"]["data"]["navigation_reference"]["dataset"]["id"] == data["dataset"]
    assert saved["route"]["points"][2][2] == "BRAVO"
    keep = dict(origin="KCVG",destination="KLAX",name="Renamed while preserving the snapshot",id=result.get_json()["id"],
                version=1,keep_reference=True)
    response = staff.post(routing,headers=headers,json=dict(keep,action="preview"))
    assert response.status_code == 200,response.get_json()
    response = staff.post(routing,headers=headers,json=dict(keep,action="save",validation=response.get_json()["validation"]))
    assert response.status_code == 200,response.get_json()
    verified = staff.get(routing+"?id="+keep["id"]).get_json()
    assert verified["route"]["points"] == saved["route"]["points"]
    assert verified["routing"]["data"]["navigation_reference"] == saved["routing"]["data"]["navigation_reference"]

    oceanic_route = dict(origin="VHHH",destination="PANC",name="Coordinate route",
                         route_string="5230N17930E DCT 5230N17930W",dataset=data["dataset"])
    response = staff.post(routing,headers=headers,json=dict(oceanic_route,action="preview"))
    assert response.status_code == 200,response.get_json()
    assert [point[2] for point in response.get_json()["route"]["points"]][1:-1] == ["5230N17930E","5230N17930W"]
