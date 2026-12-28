"""Provider-independent airport references and ordered terminal procedure legs."""
from collections import Counter
import re

from nav_reference import coordinates

SCHEMA = """
CREATE TABLE nav_airport(
    source TEXT NOT NULL, airport TEXT NOT NULL, name TEXT NOT NULL,
    lat REAL NOT NULL, lon REAL NOT NULL, elevation_ft INTEGER,
    PRIMARY KEY(source,airport));
CREATE INDEX nav_airport_ident ON nav_airport(airport,source);
CREATE TABLE nav_runway(
    source TEXT NOT NULL, airport TEXT NOT NULL, ident TEXT NOT NULL,
    lat REAL, lon REAL, length_ft INTEGER, heading_deg REAL, attributes TEXT NOT NULL,
    PRIMARY KEY(source,airport,ident), FOREIGN KEY (source,airport) REFERENCES nav_airport);
CREATE INDEX nav_runway_airport ON nav_runway(airport,ident);
CREATE TABLE nav_frequency(
    id INTEGER PRIMARY KEY, source TEXT NOT NULL, airport TEXT NOT NULL, service TEXT NOT NULL,
    frequency_mhz REAL NOT NULL, lat REAL, lon REAL, attributes TEXT NOT NULL);
CREATE INDEX nav_frequency_airport ON nav_frequency(airport,id);
CREATE TABLE nav_sector_altitude(
    id INTEGER PRIMARY KEY, source TEXT NOT NULL, reference TEXT NOT NULL, kind TEXT NOT NULL,
    start_deg INTEGER, end_deg INTEGER NOT NULL, altitude_ft INTEGER NOT NULL,
    radius_nm INTEGER, attributes TEXT NOT NULL);
CREATE INDEX nav_sector_reference ON nav_sector_altitude(reference,id);
CREATE TABLE nav_procedure(
    id INTEGER PRIMARY KEY, source TEXT NOT NULL, airport TEXT NOT NULL, kind TEXT NOT NULL,
    name TEXT NOT NULL, runway TEXT NOT NULL, transition TEXT NOT NULL,
    UNIQUE(source,airport,kind,name,runway,transition));
CREATE INDEX nav_procedure_airport ON nav_procedure(airport,kind,name,id);
CREATE TABLE nav_procedure_leg(
    variant INTEGER NOT NULL REFERENCES nav_procedure(id), sequence INTEGER NOT NULL,
    ident TEXT NOT NULL, lat REAL, lon REAL, point INTEGER REFERENCES point(id),
    directive TEXT NOT NULL, altitude TEXT NOT NULL, attributes TEXT NOT NULL,
    PRIMARY KEY(variant,sequence));
CREATE TABLE fsbuild_edge_sequence(
    edge INTEGER PRIMARY KEY REFERENCES edge(id), from_sequence INTEGER NOT NULL, to_sequence INTEGER NOT NULL,
    from_direction TEXT NOT NULL, to_direction TEXT NOT NULL);
"""

AIRPORT = re.compile(r"[A-Z0-9]{2,5}")
DESIGNATOR = re.compile(r"[A-Z0-9-]{1,15}")
RUNWAY = re.compile(r"(?:0[1-9]|[12][0-9]|3[0-6])[LCRT]?")
KINDS = {"SID", "STAR", "APP"}


def label(value, pattern, field, *, optional=False):
    value = value.strip().upper()
    if optional and not value:
        return ""
    if not pattern.fullmatch(value):
        raise ValueError(f"Invalid {field}.")
    return value


def altitude(value, minimum, maximum):
    if value in ("", None, "---"):
        return None
    value = int(value)
    if not minimum <= value <= maximum:
        raise ValueError("Numeric navigation field is outside its supported range.")
    return value


class TerminalBuilder:
    def __init__(self, builder):
        self.builder = builder
        self.db = builder.db
        self.source = builder.source["source"]

    def airport(self, airport, name, lat, lon, elevation):
        airport = label(airport, AIRPORT, "airport identifier")
        self.db.execute("INSERT INTO nav_airport VALUES(?,?,?,?,?,?)",
                        (self.source, airport, name[:120], *coordinates(lat, lon), altitude(elevation, -2000, 30000)))

    def runway(self, airport, ident, lat, lon, length, heading, attributes=""):
        airport = label(airport, AIRPORT, "runway airport")
        ident = label(ident, DESIGNATOR, "runway identifier")
        if length_ft := altitude(length, 0, 30000):
            lat, lon = coordinates(lat, lon)
        else:
            lat, lon = (None, None) if lat in ("", "---") and lon in ("", "---") else coordinates(lat, lon)
        self.db.execute("INSERT INTO nav_runway VALUES(?,?,?,?,?,?,?,?)",
                        (self.source, airport, ident, lat, lon, length_ft, altitude(heading, 0, 360), attributes[:100]))

    def communication(self, airport, service, frequency, lat, lon, attributes=""):
        airport = label(airport,AIRPORT,"communications airport")
        service = label(service,DESIGNATOR,"communications service")
        lat, lon = (None,None) if not lat and not lon else coordinates(lat,lon)
        value = float(frequency)
        if not 0 < value <= 1000:
            raise ValueError("Invalid communication frequency.")
        self.db.execute("INSERT INTO nav_frequency VALUES(NULL,?,?,?,?,?,?,?)",
                        (self.source,airport,service,value,lat,lon,attributes[:120]))

    def sector(self, reference, kind, start, end, altitude_ft, radius, attributes=""):
        reference = label(reference,DESIGNATOR,"MSA reference")
        kind = label(kind,DESIGNATOR,"MSA reference type")
        values = (altitude(start,0,359), altitude(end,1,360), altitude(altitude_ft,0,60000), altitude(radius,1,200))
        if None in values[1:3] or values[0] == values[1]:
            raise ValueError("Invalid minimum sector altitude.")
        self.db.execute("INSERT INTO nav_sector_altitude VALUES(NULL,?,?,?,?,?,?,?,?)",
                        (self.source,reference,kind,*values,attributes[:120]))

    def variant(self, airport, kind, name, runway, transition, legs, *, append=False):
        airport = label(airport,AIRPORT,"procedure airport")
        name = label(name,DESIGNATOR,"procedure identifier")
        transition = label(transition,DESIGNATOR,"transition identifier",optional=True)
        runway = label(runway,DESIGNATOR,"runway association",optional=True)
        if kind not in KINDS or not 1 <= len(legs) <= 128:
            raise ValueError("Invalid procedure type or leg count.")
        values = (self.source,airport,kind,name,runway,transition)
        if append:
            existing = self.db.execute("""SELECT id FROM nav_procedure WHERE
                source=? AND airport=? AND kind=? AND name=? AND runway=? AND transition=?""",values).fetchone()
        else:
            existing = None
        if existing:
            key = existing[0]
            start = self.db.execute("SELECT max(sequence) FROM nav_procedure_leg WHERE variant=?",(key,)).fetchone()[0]
        else:
            key = self.db.execute("INSERT INTO nav_procedure VALUES(NULL,?,?,?,?,?,?)",values).lastrowid
            start = 0
        if start + len(legs) > 128:
            raise ValueError("A procedure branch exceeds 128 legs.")
        records = []
        for sequence, (ident,lat,lon,directive,restriction,attributes) in enumerate(legs,start+1):
            ident = label(ident,DESIGNATOR,"procedure fix",optional=True)
            lat,lon = (None,None) if lat in ("","---",None) and lon in ("","---",None) else coordinates(lat,lon)
            if lat is None and not directive:
                directive = "Missing coordinates"
            anchor = self.builder.endpoint(ident,location=(lat,lon)) if ident and lat is not None else None
            records.append((key,sequence,ident,lat,lon,anchor,directive[:80],restriction[:40],attributes[:160]))
        self.db.executemany("INSERT INTO nav_procedure_leg VALUES(?,?,?,?,?,?,?,?,?)",records)

    def normalized(self, directory, rows):
        for filename, columns, add in (
            ("airports.csv","airport,name,lat,lon,elevation_ft",self.airport),
            ("runways.csv","airport,ident,lat,lon,length_ft,heading,attributes",self.runway),
            ("communications.csv","airport,service,frequency_mhz,lat,lon,attributes",self.communication),
            ("sector_altitudes.csv","reference,kind,start_deg,end_deg,altitude_ft,radius_nm,attributes",self.sector),
        ):
            if (path := directory / filename).is_file():
                keys = columns.split(",")
                for row in rows(path,keys):
                    add(*(row[k] for k in keys))
        if (path := directory / "procedures.csv").is_file():
            keys = ("airport","kind","name","runway","transition")
            fields = ("ident","lat","lon","directive","altitude","attributes")
            from itertools import groupby
            for variant, group in groupby(rows(path,(*keys,"sequence",*fields)),lambda row:tuple(row[k] for k in keys)):
                legs = []
                for number, row in enumerate(group,1):
                    if number > 128 or int(row["sequence"]) != number:
                        raise ValueError("Procedure rows must be grouped by variant and numbered consecutively from 1.")
                    legs.append(tuple(row[f] for f in fields))
                self.variant(*variant,legs)


def counts(db):
    results = dict(zip(("airports","runways","communications","msa_sectors"),db.execute("""
        SELECT (SELECT count(*) FROM nav_airport), (SELECT count(*) FROM nav_runway),
               (SELECT count(*) FROM nav_frequency), (SELECT count(*) FROM nav_sector_altitude)
    """).fetchone()))
    types = Counter(dict(db.execute("""SELECT kind,count(*) FROM (SELECT DISTINCT source,airport,kind,name
                                       FROM nav_procedure) GROUP BY kind""")))
    results.update(sids=types["SID"],stars=types["STAR"],approaches=types["APP"])
    results["procedure_legs"], = db.execute("SELECT count(*) FROM nav_procedure_leg").fetchone()
    return results
