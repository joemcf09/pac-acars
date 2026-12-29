"""FSBuild 2.4.1+ text adapter. Source data and fixtures are supplied separately."""
from collections import defaultdict
from datetime import date
from itertools import groupby
import json
import re

from nav_reference import IDENT, coordinates
from nav_terminal import AIRPORT, DESIGNATOR

DATA_FILES = ("apts.txt","ints.txt","navs.txt","awys.txt","sids.txt","stars.txt","apps.txt","aptcomms.txt","msa.txt")
METADATA_FILES = ("cycle.json","cycle_info.txt","change-log.txt")
MONTHS = {name:i for i,name in enumerate("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split(),1)}
DATE = r"(\d{2}/[A-Z]{3}/\d{4})"
HEADER = re.compile(rf";AIRAC Cycle\s*:\s*(\d{{4}})\s*\({DATE}\s*-\s*{DATE}\)\s*-\s*Ver\.(\d+)\s*", re.I)


def published_date(value):
    day,month,year = value.upper().split("/")
    if month not in MONTHS:
        raise ValueError("Invalid FSBuild validity month.")
    return date(int(year),MONTHS[month],int(day)).isoformat()


def metadata(directory, source):
    expected = set(DATA_FILES + METADATA_FILES)
    files = {}
    for file in directory.iterdir():
        if not file.is_file():
            continue
        name = file.name
        if match := re.fullmatch(r"(cycle|cycle_info|change-log)\(\d+\)(\.(?:txt|json))",name):
            name = match[1]+match[2]
        if name in expected:
            if name in files:
                raise ValueError(f"Multiple copies of {name}.")
            files[name] = file
    missing = expected - files.keys()
    if missing:
        raise ValueError("Missing FSBuild files: " + ", ".join(sorted(missing)))
    for filename in METADATA_FILES:
        if files[filename].stat().st_size > 64*1024:
            raise ValueError(f"{filename} exceeds the metadata limit.")
    cycle = json.loads(files["cycle.json"].read_text(encoding="utf-8-sig"))
    if not isinstance(cycle,dict) or not re.fullmatch(r"\d{4}",str(cycle.get("cycle",""))) or not re.fullmatch(r"\d{1,8}",str(cycle.get("revision",""))):
        raise ValueError("Invalid FSBuild cycle metadata.")
    code,revision = str(cycle["cycle"]),str(cycle["revision"])
    try:
        effective, expires = (date.fromisoformat(s).isoformat() for s in cycle["validityPeriod"].split("/"))
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise ValueError("FSBuild cycle.json needs a valid effective and expiration date.") from exc
    if effective > expires:
        raise ValueError("FSBuild validity dates are inverted.")
    notice = files["cycle_info.txt"].read_text(encoding="cp1252")
    change = files["change-log.txt"].read_text(encoding="cp1252")
    declared = re.search(r"AIRAC cycle\s*:\s*(\d{4})\s+Version\s*:\s*(\d+)",notice,re.I)
    validity = re.search(rf"Valid \(from/to\)\s*:\s*{DATE}\s*-\s*{DATE}",notice,re.I)
    history = re.search(r"Revision\s+(\d+).*AIRAC cycle\s+(\d{4})",change,re.I)
    if (not declared or declared.groups() != (code,revision) or not validity
            or tuple(map(published_date,validity.groups())) != (effective,expires)
            or not history or history.groups() != (revision,code)):
        raise ValueError("FSBuild metadata files do not agree on AIRAC cycle, revision and dates.")
    for key,value in (("cycle",code),("effective_date",effective),("valid_through",expires)):
        if source[key] and source[key] != value:
            raise ValueError(f"Declared {key} disagrees with the FSBuild package.")
        source[key] = value
    source.update(revision=revision, provider=str(cycle.get("provider",""))[:200],
                  manufacturer=str(cycle.get("manufacturerLong",""))[:200], fsbuild_metadata=cycle,
                  source_license_notice=notice, change_log=change)
    provider = source["provider"].strip()
    source["source"] = source["source"] or (provider if provider.isprintable() else "FSBuild")
    source["version"] = source["version"] or f"AIRAC {code} rev {revision}"
    source["name"] = source["name"] or f'{source["source"]} · {source["version"]}'[:1000]
    return (code, revision, effective, expires), files


def procedure_blocks(rows):
    """Bound working memory to one airport and check the enclosing airport key."""
    airport = None
    records = []
    for number, line in rows:
        if line.startswith("["):
            if airport:
                yield airport,records
            airport = line.removeprefix("[").removesuffix("]")
            if not line.endswith("]") or not AIRPORT.fullmatch(airport):
                raise ValueError(f"Invalid airport section at line {number}.")
            records = []
        elif airport and len(records) < 50000:
            records.append((number,line))
        else:
            raise ValueError(f"Procedure row without a valid bounded airport section, line {number}.")
    if airport:
        yield airport,records


def terminal_leg(line):
    return (line[15:21].strip(),line[58:70].strip(),line[70:82].strip(),line[21:36].strip(),
            line[36:45].strip(),line[82:].strip())


def import_package(builder, terminal, expected, files, read_text):

    def rows(filename):
        with read_text(files[filename],"cp1252") as stream:
            header = HEADER.fullmatch(next(stream,"").strip())
            if not header or (header[1],header[4],published_date(header[2]),published_date(header[3])) != expected:
                raise ValueError(f"{filename} has a missing or inconsistent AIRAC header.")
            for number, raw in enumerate(stream,2):
                line = raw.rstrip()
                if line.startswith(";"):
                    if "AIRAC" in line.upper():
                        raise ValueError(f"{filename} contains a second AIRAC header.")
                    continue
                if line:
                    yield number,line

    def file(filename, parse):
        count = 0
        for number,line in rows(filename):
            try:
                parse(number,line)
            except (IndexError,TypeError,ValueError) as exc:
                raise ValueError(f"{filename}, line {number}: {exc}") from exc
            count += 1
        builder.source.setdefault("source_rows",{})[filename] = count
        if not count:
            raise ValueError(f"No records in {filename}.")

    def airport(_,line):
        ident,name,elevation,lat,lon,*runways = line.split()
        terminal.airport(ident,name.replace("_"," "),lat,lon,elevation)
        for runway in runways:
            designator,length,lat,lon,heading,attributes = runway.split("_")
            terminal.runway(ident,designator,lat,lon,length,heading,attributes)

    file("apts.txt",airport)

    def reference_point(number,line,kind):
        ident = line[:10].strip().upper()
        if not IDENT.fullmatch(ident):
            coordinates(line[50:63],line[63:77])
            builder.issue("non_route_identifier", "waypoint/navaid")
            return
        lat,lon = coordinates(line[50:63],line[63:77])
        if kind=="FIX":
            region,frequency,attributes = "",None,line[77:].strip()
        else:
            kind,frequency,region = line[77:].split(maxsplit=2)
            frequency,attributes = float(frequency)*(1 if kind=="NDB" else 1000), ""
        builder.add_point((kind,number),ident,lat,lon,kind,region=region,frequency=frequency,
                          classification=attributes,name=line[10:50].strip().replace("_"," "))

    file("ints.txt",lambda n,line:reference_point(n,line,"FIX"))
    file("navs.txt",lambda n,line:reference_point(n,line,"NAVAID"))

    previous = None
    def airway(_,line):
        nonlocal previous
        name,seq,ident,lat,lon,band,*restrictions = line.split()
        seq = int(seq)
        if seq < 1 or band not in ("L","H","B") or restrictions not in ([],["F"],["B"]):
            raise ValueError("Invalid airway sequence, class or direction.")
        position = coordinates(lat,lon)
        key = builder.endpoint(ident,location=position)
        direction = restrictions[0] if restrictions else "N"
        if previous and previous[0] == name and seq==previous[1]+1:
            old_name,old_seq,old_key,old_band,old_direction = previous
            lower = old_band in ("B","L") and band in ("B","L")
            higher = old_band in ("B","H") and band in ("B","H")
            if not key or not old_key or key == old_key:
                builder.issue("unlinked_airway_record",name)
            elif old_direction != "N" and direction != "N" and old_direction != direction:
                builder.issue("conflicting_airway_directions",name)
            elif not lower and not higher:
                builder.issue("incompatible_airway_bands",name)
            else:
                allowed = old_direction if old_direction != "N" else direction
                for airway_band in ([1] if lower else []) + ([2] if higher else []):
                    if edge := builder.add_edge(old_name,old_key,key,airway_band,allowed):
                        terminal.db.execute("INSERT INTO fsbuild_edge_sequence VALUES(?,?,?,?,?)",
                                            (edge,old_seq,seq,old_direction,direction))
        elif previous and previous[0] == name:
            builder.issue("disconnected_airway_sequence",name)
        previous = (name,seq,key,band,direction)
    file("awys.txt",airway)

    def communication(_,line):
        terminal.communication(line[:5],line[5:9],line[9:17],line[21:32].strip(),line[32:44].strip(),
                               " ".join((line[17:21].strip(),line[44:].strip())).strip())
    file("aptcomms.txt",communication)

    def sector(_,line):
        fields = line.split()
        if len(fields)<4 or not all(value.isdecimal() for value in fields[2:]):
            builder.issue("unsupported_msa_layout","MSA source row")
            return
        ref,kind,bearing,height,*extra = fields
        radius = extra.pop(0) if len(extra)%2 else None
        for limit,alt in [(bearing,height),*zip(extra[::2],extra[1::2])]:
            terminal.sector(ref,kind,None,int(limit) or 360,int(alt)*100,radius,
                            attributes="Source bearing; angular limits unverified")
    file("msa.txt",sector)

    def departures_arrivals(filename, kind):
        total = 0
        for airport,records in procedure_blocks(rows(filename)):
            total += len(records)+1
            layouts = defaultdict(set)
            branches = defaultdict(list)
            for number,line in records:
                try:
                    if line.startswith("T "):
                        _,name,designator,runways = line.split()
                        if name != designator:
                            builder.issue("alternate_procedure_designator",name)
                        layouts[name].update(runways.split(","))
                    else:
                        key = line[:15].strip()
                        if not key or len(line) < 73:
                            raise ValueError("Incomplete terminal procedure row.")
                        branches[key].append((line[45:58].strip(),terminal_leg(line)))
                except (IndexError,TypeError,ValueError) as exc:
                    raise ValueError(f"{filename}, line {number}: {exc}") from exc
            for name, available in layouts.items():
                common = branches.get(name,[])
                transitions = {}
                for key, legs in branches.items():
                    parts = key.split(".")
                    if len(parts) == 2 and parts[0 if kind=="SID" else 1] == name:
                        transitions[parts[1 if kind=="SID" else 0]] = legs
                for runway in sorted(available | {r for r,_ in common if r not in ("","---")}):
                    if runway in ("","---"):
                        runway = ""
                    main = [leg for r,leg in common if r in ("","---",runway)]
                    for transition, legs in ({"":[]} | transitions).items():
                        extension = [leg for r,leg in legs if r in ("","---",runway)]
                        if transition and not extension:
                            continue
                        track = main+extension if kind=="SID" else extension+main
                        if not main:
                            builder.issue("missing_procedure_common_path",name)
                            track.insert(0,("",None,None,"Missing common path","",""))
                        terminal.variant(airport,kind,name,runway,transition,track)
        if not total:
            raise ValueError(f"No records in {filename}.")
        builder.source.setdefault("source_rows",{})[filename] = total

    departures_arrivals("sids.txt","SID")
    departures_arrivals("stars.txt","STAR")

    total = 0
    for airport,records in procedure_blocks(rows("apps.txt")):
        total += len(records)+1
        def identity(row):
            _,line = row
            return line[:5].strip(),line[5:10].strip(),line[70:76].strip().strip("-")
        for (runway,name,transition), branch in groupby(records,identity):
            legs = [(line[10:16].strip(),line[46:58].strip(),line[58:70].strip(),line[16:32].strip(),
                     line[39:46].strip()," ".join((line[32:39].strip(),line[76:].strip())).strip()) for _,line in branch]
            # Approach directives and branch roles are reference-only. Do not execute them.
            try:
                terminal.variant(airport,"APP",name,runway,transition,legs,append=True)
            except (TypeError,ValueError) as exc:
                raise ValueError(f"apps.txt, {airport} runway {runway}: {exc}") from exc
    if not total:
        raise ValueError("No records in apps.txt.")
    builder.source.setdefault("source_rows",{})["apps.txt"] = total
