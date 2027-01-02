# Operational census

Run `tools/fin04_census.py` with the finance, cargo and system diagnostic archives, `--end 2027-01-02` and a writable `--scratch` path outside the repository. The tool verifies the capture family, extracts only SQLite evidence and connects read-only. It emits an aggregate per-airport report without retaining pilot, tail, AWB or booking identifiers. Keep project-specific diagnostic inputs and generated station-level output in controlled storage.

All windows end before January 2 at 00:00 UTC, because the captures were taken during that day. Separate the 30-day and 90-day windows. Human arrival and departure records use accepted, delivered and delivered-late PIREP filing dates. Otto and system operations use completion dates. The same completed leg supplies one departure and one arrival. Pending and rejected Human rows, failed movements, uncompleted Otto operations, schedule demand and generated cargo are excluded from completed movement totals.

| Window | Human legs | Otto legs | System legs | Cargo custody-arrival events |
|---|---:|---:|---:|---:|
| 30 days | 188 | 139 | 30 | 1,597 |
| 90 days | 362 | 139 | 30 | 2,306 |

The census contains 364 airports with stock, activity, retained schedule or founding-hub designation. The dated SOC projection is empty. Cargo arrival evidence identifies recorded custody, including intermediate transfer events. A current shipment weight joined to a custody event is a labeled proxy. It does not establish physical load or unload weight, how much cargo stayed onboard, staffing, or ULD administration. Archived data lacks a consistently linked physical handling event record with timing and weight. The tool excludes synthetically generated stock from completed handling. Free stock is a capture-time snapshot, with no verified observed capacity denominator. Actual ground-interval overlap and timestamped ULD handling were unavailable.

| Founding hub | 90-day movements | Illustrative ramp person-hours per month | Initial model to review |
|---|---:|---:|---|
| KCVG | 124 | 140.00 | Headquarters and primary self-handled |
| PANC | 87 | 103.33 | Hybrid |
| LIMC | 60 | 64.67 | Hybrid |
| KMIA | 57 | 61.33 | Hybrid |
| VHHH | 14 | 18.00 | Hybrid under review |
| OMDW | 9 | 10.67 | Hybrid under review |

Regular non-hubs with at least 24 movements in 90 days are proposed as contracted. Less frequent observed stations are proposed as ad hoc. An inventory-only station has no evidenced new staffing requirement. These model assignments are advisory. The hours proxy counts two person-hours for a nominal narrowbody movement and four for a widebody movement. Divide by 130 to estimate workload-equivalent FTE before coverage floors, supervision, surge and regional adjustments. Those hours measure ordinary ramp work and cannot be used as additive expense while flight handling remains in force. The zero-cost rollout recommendation for any station without clearly distinct, verified service is to leave commitments empty.
