# Verification evidence

## Targeted packing

The matched fixtures use one synthetic warehouse inventory per corridor, a fixed candidate order, one aircraft and one gross-payload limit. The first case uses the historical generated markings. The second applies classification changes to those same modeled quantities. The third adds the packaged-food compatibility cohort. These cases do not reproduce production shipment records or validate a production release.

| Synthetic case | Candidates | Accepted before → classification → combined | Gross pounds before → combined | Positions before → combined |
| --- | ---: | ---: | ---: | ---: |
| LIMC–KJFK, B777F | 113 | 32 → 40 → 41 | 152,756 → 200,234 | 35 → 37 |
| PHNL–KLAX, B777F | 21 | 21 → 21 → 21 | 163,210 → 162,945 | 20 → 19 |
| VHHH–PANC, B747-8F | 50 | 34 → 34 → 34 | 258,516 → 258,516 | 32 → 32 |
| ZSPD–PANC, B747-400F | 50 | 32 → 32 → 32 | 237,132 → 237,132 | 30 → 30 |
| RJAA–PANC, B777F | 42 | 30 → 30 → 30 | 222,072 → 221,277 | 22 → 19 |
| PANC–KORD, B747-400F | 50 | 32 → 32 → 32 | 235,012 → 235,012 | 22 → 22 |
| PANC–KCVG, B777F | 50 | 30 → 30 → 30 | 221,542 → 221,542 | 20 → 20 |
| PANC–KLAX, B777F | 50 | 29 → 30 → 30 | 219,881 → 222,337 | 27 → 23 |
| EDDF–KCVG, B747-8F | 50 | 34 → 34 → 34 | 258,516 → 258,251 | 32 → 31 |
| EBLG–KCVG, A330-300P2F | 50 | 18 → 18 → 18 | 129,759 → 129,759 | 11 → 11 |
| SKBO–KMIA, B767-300F | 50 | 14 → 14 → 14 | 99,980 → 99,726 | 14 → 13 |

Milan carries 47,070 lb more net freight and adds seven multi-AWB positions. The historical-marking case has no compatible remaining position envelopes for the rejected AWBs despite retaining 72,144 lb of payload allowance. After both changes it carries 190,551 lb net and has 24,666 lb of payload allowance remaining. This is a position-envelope bottleneck similar to the owner report, with 35 occupied positions in the initial synthetic case versus 37 in the reported loadsheet. The catalogue change removes simulated restrictions and makes no physical capacity change.

Honolulu carries the same 157,910 lb of net freight in one fewer position. The weight decrease is 265 lb less tare. Fresh produce with unverified product-specific cooling remains restricted and native onward partner handling still depends on ULD-01B.3. The controlled Honolulu input represents the route-compatible subset. It leaves the owner’s station-wide excluded inventory as a separate production observation.

The [raw targeted results](evidence/targeted-packing.json) include AWB identities and rejection reasons, whole pieces, chargeable kilograms, deck counts, position utilization, volume, remaining capacity, tare and NOTOC. The benchmark calls the normal allocation and load-building code and asserts preliminary/final parity. The existing ULD-01A and ULD-01B fleet tests exercised all 13 aircraft locally. The matched ULD-01B.2 performance oracle and movement accounting remain separate acceptance gates.

## Staff and dispatch

The [registry-driven geometry matrix](evidence/staff-layout.json) records 588 passing checks across 42 owner-accessible Staff pages, both designs and the requested viewport sizes. Six additional registry entries were role-scoped standalone links or unavailable behind a feature. The checks compare workspace, breadcrumb, heading and body coordinates before and after navigation toggles. The recorded viewport sweep found no document-width overflow. It does not establish functional acceptance of every page state and role.

- [PHNL opportunities](evidence/otto-opportunities-phnl.png)
- [Otto loadsheet desktop](evidence/otto-loadsheet-desktop.png)
- [Otto loadsheet mobile](evidence/otto-loadsheet-mobile.png)
- [Human cargo selection and handling controls](evidence/human-cargo-selection.png)
- [Route search and concurrent performance](performance.md)

The packing and opportunity probes use isolated test data. The regular Staff workspace test and scoped observer/role tests cover the existing authorization and browser navigation contracts. The Cargo Integrity review endpoint is a privileged read under the existing cargo-demand management capability. The opportunity window uses a bounded in-memory view per open Otto workspace, with explicit refresh and snapshot age. The planning and release endpoints continue to read live data.

## Release verification status

- Linux package installation, upgrade, browser fallback and uninstall passed in the isolated Linux fixture. Hosted Linux and Windows packages passed on the initial draft revision. Final-head hosted jobs need to be checked independently.
- The first full local backend run passed 276 of 283 test files. The Staff observer and role-inventory failures were corrected. Warehouse custody, stock diagnostics and warehouse infrastructure passed on targeted reruns. ACARS site discovery and the planning-contract failures reproduced on upstream.
- Targeted Chromium loadsheet, planning handoff and Staff alignment reruns passed. The isolated archive startup and versioned deploy and rollback checks preserved fixture data. The harness's original two-second check immediately after a restart missed readiness. A supplemental loopback run using the existing deployment health timeout reached `/up` in three seconds after the additive test column and passed all 19 checks, with the seeded reservation intact. See the draft PR checks for the exact-head hosted results.
- Concurrent probes exposed SQLite writer contention. A clean run across the prescribed 1, 5 and 10 Human users, with successful ACARS checkpoints and queued releases, remains a merge gate. The classification fixture, packing preview and route board do not establish that gate.
- The owner’s authorized production acceptance and Treasury reconciliation remain pending.
