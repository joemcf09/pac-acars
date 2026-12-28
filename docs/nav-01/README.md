# NAV-01 · Navigation reference and Preferred Routings

PAC resolves enroute routes from a locally hosted SQLite reference. Staff review a route before saving a directional preferred routing for Otto. A dataset change applies to subsequent resolutions. Stored routes and completed flights retain their validated points and provenance. This workspace is for flight simulation.

- [Source rights, versions and geographic coverage](sources.md)
- [Coverage assessment and performance](coverage.md)
- [Reference design and supported imports](reference.md)
- [Staff operations and staging acceptance](staff-guide.md)

## Upstream assessment

| PAC component | Integration |
| --- | --- |
| Airport and aircraft reference | The editor reuses the PAC airport picker and fleet applicability selector from OTTO-ROT-01A. Airport names and positions come from PAC's existing catalogue. |
| Preferred Routings | The existing directional keys, lifecycle states, default scopes, optimistic versions, permissions and manual coordinate editor remain in the same workspace. The route API persists a source snapshot after successful review. |
| Dispatch and SimBrief | Scheduled and unscheduled OFP review open the same editor. Airport and aircraft values come from PAC selections. OFP data remains in the dispatch session and existing plan flow. |
| Geometry, map and airspace | Enroute geometry uses shared great-circle distances and existing route points. Leaflet uses PAC's basemap, arc and hazard overlay. The existing server conflict-zone and dispatch feasibility checks run. |
| SOC and Otto continuations | Existing planning methods, explicit decisions and fallback policy use stored geometry. Basic, Advanced and legacy selection, technical-stop custody, freight and settled amounts use the existing release and settlement paths. |
| Automated ferry | The shared interface can supply reference geometry to a future ferry consumer. The current itinerary and cost model continue to govern ferry planning. |
| Staff administration | The Navigation Data tab uses Otto view access. CEO and Site Administrator authorities already used by Staff configuration gate imports, activation and rollback. |
| Database and deployment | The navigation folder carries its own catalogue and immutable databases. The ordinary site deploy packages the modules. The existing recovery archive captures the persistent navigation folder with the rest of PAC data. |

## PAC Roadmap update for the owner

**NAV-01 · Navigation Reference Service and Preferred Routing Modernization.** Consolidates OTTO-ROT-01A into draft PR #249 against upstream main. Adds locally hosted reference data, an auditable dataset workflow, route string validation, map references and SimBrief review handoff. FAA NASR was the strongest U.S. staging candidate on the published 300-route sample. Age-related coordinate mismatches disqualify unreviewed FlightGear as a worldwide production default. International acceptance remains open pending authorized representative routes. The private Roadmap was not visible to the connected GitHub account. The PR and linked evidence record the coverage and performance measurements, source rights, remaining limitations and owner acceptance status.
