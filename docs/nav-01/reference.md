# Reference design and supported imports

## Storage and interfaces

The Staff API opens a small catalogue in the navigation folder under PAC_DATA_DIR. PAC_NAVDATA_DIR optionally points to another persistent directory. Each imported generation has a schema-versioned SQLite file opened read-only. Source metadata and the audit stay outside logbook.db. The operational database retains the points actually used for a saved routing and dispatch snapshot. The reference can serve future PAC consumers independently of Otto and the operational database engine.

The shared Python module exposes exact, region- and type-qualified lookup, autocomplete, batch lookup, airway membership and expansion, bounded spatial queries, oceanic parsing, route parsing, distances and geometry. Import builds a new SQLite file and reports record counts and integrity findings. The catalogue advances atomically in a serialized, revision-checked transaction after SQLite validation. Concurrent readers continue on the same immutable file. A reference-based route save checks its route and dataset versions and requires a preview bound to the submitted data. A saved geometry can be reviewed under a different active version without silently re-resolving it.

Search uses identifier, airway and SQLite R-tree indexes. Autocomplete returns at most 20 candidates. Viewport queries are bounded by zoom and extent and return at most 150 point or segment objects, or 12 FIR lines. The browser debounces requests and caches bounded results for 15 seconds. The import limit is 32 MiB per upload request, 120 MiB unpacked per ZIP, 64 MiB decoded per text file, and 8 KiB per text line. The graph search has bounds on path length, queue and visited work. No background worker is needed.

## Sources and formats

ZIP packages may contain subfolders. Only recognized basenames are read. The file list rejects duplicate recognized names and unsafe paths. The selected format identifies the package. Optional details record a display name, provider, release, effective date, source URL, cycle, attribution, precedence, coverage and assessment summary.

| Format | Files and interpretation |
| --- | --- |
| FlightGear and legacy X-Plane | fix.dat, nav.dat and awy.dat, or earth_ equivalents, optionally gzip-compressed. Fix 600, nav 810, airway 640. Legacy airway endpoints require a unique identifier and original position match within 1 NM. Unlinked segments and non-conventional identifiers are reported and excluded. |
| X-Plane 11/12 | earth_fix.dat versions 1100, 1101, 1200, earth_nav.dat versions 1100, 1150, 1200, and earth_awy.dat version 1100. AWY1101 is the revised spec for the 1100 header. Endpoints require an identifier, region and class match in their own source. Terminal records retain their scope and are excluded from enroute routing. Paired DME and approach components are omitted from routing. Frequency is normalized to kHz. [Laminar specifications](https://developer.x-plane.com/article/navdata-in-x-plane-11/). |
| FAA NASR | FIX_BASE.csv, NAV_BASE.csv, AWY_BASE.csv and AWY_SEG_ALT.csv from the same effective date. Links contiguous published positions by source keys and marks unlinked or documented gaps. IFR and operational restricted navaids are included for reference. Separate directional minimum-altitude entries are reported when they cannot be projected to a common floor. FAA preferential-direction policies and cruise-level planning remain outside enroute topology validation. [NASR layouts and packages](https://www.faa.gov/air_traffic/flight_info/aeronav/Aero_Data/NASR_Subscription/2026-12-24/). |
| OurAirports | navaids.csv, with source ID, radio type, position, frequency and usage. [Data and dictionary](https://ourairports.com/data/). |
| FSBuild | All 12 files in one consistent text release. Hosted reuse requires written authorization. See [FSBuild formats and limitations](fsbuild.md). |
| PAC normalized CSV | waypoints.csv is required. navaids.csv and airway_segments.csv are optional. Example records below are synthetic. |

Databases with conflicting effective dates or incompatible file versions in one source fail validation. Where applicable, the importer checks gzip integrity, fields and column counts, identifiers, coordinate ranges, foreign keys and SQLite consistency. Altitudes remain available for inspection and are informational for Otto planning.

### PAC normalized CSV

Use UTF-8 with the documented headings. Extra columns are accepted. Point keys are unique across both tables in one source. Identifiers are 1–10 uppercase letters or digits. Coordinates use signed decimal degrees. Scope is enroute or terminal. Region is an ICAO or FIR identifier and may be blank.

~~~csv
key,ident,lat,lon,scope,region
training-a,ALPHA,43,-90,enroute,K1
training-b,BRAVO,44,-91,enroute,K1
~~~

Optional navaids.csv supports frequency_khz, classification and name. Types include VOR, VOR/DME, VORTAC, NDB, NDB/DME, DME and TACAN.

~~~csv
key,ident,lat,lon,scope,region,type,frequency_khz,classification,name
training-vor,NVA,43.2,-90.2,enroute,K1,VOR,115500,,Training station
~~~

Optional airway_segments.csv endpoints use source-local enroute keys. Band 1 means low and 2 high. Direction N is both ways, F is entry to exit and B is the reverse. Bounds are feet or blank.

~~~csv
airway,from_key,to_key,direction,band,bottom_ft,top_ft
J74,training-a,training-b,F,2,18000,45000
~~~

A package can carry authorized fir_boundaries.geojson. Use a GeoJSON FeatureCollection of simplified LineString or MultiLineString features with properties.ident and optional properties.name. Coordinates use standard longitude, latitude order. Split lines at ±180°. The importer bounds feature, line and vertex counts. The package declaration covers source display rights and effective date.

The offline tool accepts source metadata as a JSON array. Each item requires directory and format. Optional keys are name, source, version, license, reuse_confirmed, rights_reference, effective_date, valid_through, cycle, coverage, coverage_summary, attribution, priority and url. FSBuild reads its published provider and cycle metadata from the package.

### Optional supplemental airport and terminal CSV

Use these precise headings. Runways refer to an airport in the same source. Procedure rows must be grouped by airport, kind, name, runway and transition, with sequence starting at 1. The kind is SID, STAR or APP. APP is for inspection. Unavailable leg coordinates can be blank and produce a reference-only leg. Position is signed decimal degrees, elevations and heights are feet, communication frequency is MHz and radius is nautical miles.

~~~csv
airports.csv: airport,name,lat,lon,elevation_ft
runways.csv: airport,ident,lat,lon,length_ft,heading,attributes
communications.csv: airport,service,frequency_mhz,lat,lon,attributes
sector_altitudes.csv: reference,kind,start_deg,end_deg,altitude_ft,radius_nm,attributes
procedures.csv: airport,kind,name,runway,transition,sequence,ident,lat,lon,directive,altitude,attributes
~~~

Schema version 2 adds these tables. The reader still supports existing version 1 databases. NAV-01A adds a small SOC reservation table to the operational database with an additive migration. Take the ordinary PAC backup before deploying and keep the active and previous reference files with their catalogue.

### Reconciliation and parser limits

Source-specific point and edge identities survive a merge. Identical names never join airway graphs. Equal-kind points within 0.05 NM and with compatible regions may be treated as equivalent candidates. Source precedence ranks these and other plausible matches. Airway membership, route continuity, region and classification rank remaining alternatives. Staff confirm conflicting or geographically implausible candidates. A nearby, higher-priority terminal record can flag an older enroute position for review. Geographic coverage descriptions do not authorize rewriting coordinates or connecting two sources at a guessed boundary.

The report preserves duplicate identifiers, coordinate and region conflicts, unlinked or disconnected edges and source details. Some designators legitimately have separate regional components. Expansion requires a connected, permitted and unambiguous path. A composite displays source ages independently and has no single AIRAC designation.

Route entry accepts named fixes and navaids, DCT, airways between named reference points, ICAO whole-degree and degrees/minutes coordinates and common oceanic grid shorthand. The parser preserves supported speed or altitude amendments on named points and resolves supported terminal variants. Unsupported procedures, radial/distance fixes and adjacent airways without a named junction require Staff review. The existing Leaflet basemap is Mercator, so display compresses or clips extreme polar latitudes. Stored positions and great-circle distances are independent of projection. Selected route lines and airway overlays unwrap longitude across the International Date Line.
