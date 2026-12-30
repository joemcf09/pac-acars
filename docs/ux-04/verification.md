# UX-04 · Fleet Catalogue and Fleet Locations

**Staging status: ready for owner evaluation after the PR checks pass.** All 13 approved catalogue profiles are included. The owner decides when to stage, merge or deploy.

The [expanded UX-04 operations and acceptance record](operations.md) includes Otto, Staff, Crew Room, retired-airframe and cargo-station verification.

## Fleet data and release integrity

The catalogue reads current PAC aircraft definitions and a grouped airframe count when the page loads. All, Narrowbody and Widebody show types with at least one in-service airframe. In-flight, reserved and maintenance-restricted aircraft count toward the total. Aircraft on order, in delivery, stored or individually retired do not. Configured lower-deck equipment distinguishes narrowbody and widebody types in the stock catalogue. Active custom types without a configured layout appear under All.

Catalogue-retired types and types classified as PAC Heritage appear exclusively under Heritage, including when they have zero active airframes. They retain their artwork, specifications and applicable liveries. Every catalogue filter sorts by configured maximum takeoff weight in ascending order, then by aircraft model name. Types without a configured weight appear last.

Fleet Locations reads the airframe table, active human bookings, PAC ACARS position observations, Otto flights, rotations, commercial commitments and maintenance in one read transaction. An Otto flight recorded en route has no ground station. The recorded Otto arrival supplies the station during settlement. A human aircraft that has landed but whose movement has yet to be recorded displays unknown location. Stale airborne ACARS observations also display unknown until PAC has a current ground or flight record. The pilot endpoint returns registration, aircraft type, current station and coarse availability. Otto inspection adds operational restrictions and assignment references. Dispatch shortcuts still require the existing dispatch grant and feature flag.

Immediate Unscheduled Positioning / Cargo in Otto Ops offers only eligible current ground stations. Changing the origin, type or tail refreshes availability. The chosen origin goes to the existing route planner and the reviewed release binds the airframe, type and origin. Commit rechecks eligibility and location inside the existing immediate transaction. Scheduled-flight search, timed SOC services and advance rotations retain their planning controls and route-specific checks.

The deployment ZIP includes the master images, responsive derivatives and manifest. The web release excludes repository documentation and screenshots to stay below the existing package limit.

## Artwork inventory

The eight archive masters matched the supplied SHA-256 inventory. The other five came directly from the owner’s attached PNGs. All 13 are 1536 × 1024 RGBA images. Each has 480 px and 960 px WebP derivatives. The masters are retained byte for byte and the deployed manifest records their digests and paths.

| Fleet code | Master |
| --- | --- |
| A306F | Included |
| A332F | Included · A330-300P2F, ICAO A333 |
| B722F | Included |
| B732F | Included |
| B733F | Included |
| B738F | Owner attachment · PAC 737-800BCF Freighter in Red and White |
| B742F | Included |
| B744F | Owner attachment · PAC Boeing 747-400F Freighter Profile |
| B748F | Included |
| B752F | Included |
| B763F | Owner attachment · PAC Boeing 767-300F Freighter |
| B77F | Owner attachment · PAC Boeing 777F red-white freighter profile |
| MD11F | Owner attachment · PAC MD-11F Red-White Freighter |

Artwork is illustrative. Aircraft without an approved profile, or with an unavailable image file, display the local fallback.

## Screenshots

Screens use the same isolated PAC fixture against upstream `fd3ec4a` and the UX-04 branch. Desktop is 1440 × 1000 in light mode. Mobile is 390 × 844 in dark mode.

| View | Desktop | Mobile |
| --- | --- | --- |
| Original Fleet | [Desktop](screenshots/before-catalogue-desktop.jpg) | [Mobile](screenshots/before-catalogue-mobile.jpg) |
| Original Otto positioning | [Desktop](screenshots/before-otto-positioning-desktop.jpg) | [Mobile](screenshots/before-otto-positioning-mobile.jpg) |
| Fleet catalogue | [Desktop](screenshots/catalogue-desktop.jpg) | [Mobile](screenshots/catalogue-mobile.jpg) |
| Aircraft details | [Desktop](screenshots/aircraft-details-desktop.jpg) | [Mobile](screenshots/aircraft-details-mobile.jpg) |
| Pilot Fleet Locations | [Desktop](screenshots/pilot-locations-desktop.jpg) | [Mobile](screenshots/pilot-locations-mobile.jpg) |
| Staff Fleet Locations | [Desktop](screenshots/staff-locations-desktop.jpg) | [Mobile](screenshots/staff-locations-mobile.jpg) |
| Otto eligible origins | [Desktop](screenshots/otto-origins-desktop.jpg) | [Mobile](screenshots/otto-origins-mobile.jpg) |

## Performance and contention

Run `python tools/benchmark_fleet_locations.py --repo <checkout>` separately against clean upstream and the candidate. The comparison uses 286 tails across the PAC reference fleet. There are 20 idle lookup samples and 10 while a pilot books a tail, Otto attempts the same tail after the pilot's claim and a separate Otto session releases another tail. The workload uses isolated state, process-local SQLite and no application-level cache for the fleet snapshot.

| Origin lookup | Upstream `fd3ec4a` | UX-04 |
| --- | ---: | ---: |
| Idle median / max | 21.76 / 41.24 ms | 8.71 / 9.83 ms |
| Idle SELECT statements | 3,394 | 14 |
| Concurrent median / max | 80.88 / 116.90 ms | 21.16 / 31.30 ms |
| Concurrent SELECT statements | 3,370–3,394 | 14 |
| Eligible tails before writes | 281 | 281 |

The pilot booking succeeded, Otto received HTTP 409 for that same aircraft and the separate Otto release succeeded in both runs. The single successful release took 76 ms on clean upstream and 54 ms on the candidate under contention. Single writer samples describe this run only. The isolated backend check additionally moves a reviewed tail before commit and races two Staff sessions for one tail. Only one release succeeds, and the failed relocation attempt leaves the aircraft available at its new station.

## Verification commands

- `python tools/run_tests.py --no-ui` passed all 258 test files locally with the Cloud loopback addresses excluded from the proxy.
- `python tests/test_ux_04_fleet_browser.py` passed the pilot and Staff flows in Chromium on the two viewports above.
- `python -m pytest tests/test_deploy_package.py` verifies the actual website archive, including all 13 masters, both WebP sizes and the manifest over Flask's public static routes.
- `python acars_client/build/build_linux.py --output <directory>` and the unprivileged Linux installation smoke test passed locally. The Windows installer and ZIP require the GitHub Windows runner.
- GitHub Actions links the full backend, Chromium and both ACARS packaging checks to the exact PR commit.

## Owner staging acceptance

- Confirm all 13 artwork originals are present in the website ZIP. Open the stock catalogue on desktop and mobile in both themes, check all filters, and verify the A332F code displays ICAO A333.
- On isolated staging data, retire or remove the last in-service airframe of a regular type. Reload Fleet and confirm the type disappears from the active filters. Add a tail and confirm the type returns. Repeat with the only in-service tail reserved, in flight or in maintenance and verify the type stays visible.
- Open Heritage and verify both a retired type with zero active airframes and an in-service PAC Heritage type appear there exclusively. Check weight order across all four filters and confirm a type with no configured MTOW appears after the weighted entries.
- Compare active counts against Staff Airframes and verify payload, nominal range, ULD limits and livery links for a widebody and a narrowbody.
- Sign in as a pilot. Open Fleet Locations from a type, filter by registration and station, refresh after a movement, and verify keyboard focus returns on Escape. Check that airborne and unknown locations display separately.
- Sign in as Otto inspection Staff and then as a dispatcher. Compare station counts and assignment detail, confirm the observer cannot plan a release, and verify the dispatcher's shortcut preselects the intended aircraft or origin.
- In Otto Unscheduled Positioning / Cargo, select a type, then an origin. Confirm the tail list changes. Reserve or move the chosen tail from a second authorized session before release and verify the stale review is rejected. Reopen the selector to confirm live eligibility.
- Check one future SOC Basic or Advanced release and one mixed or legacy rotation with the usual planning source. Verify the reviewed release and subsequent settlement through the existing owner workflow.
- Review the final PR checks for the website deployment ZIP, the backend, Chromium, and the Linux and Windows ACARS packages before accepting.

## Proposed PAC Roadmap entry

**UX-04 · Fleet Catalogue Redesign and Fleet Locations.** Implemented catalogue, pilot Fleet Locations and Otto station availability views. Attach the PR, screenshots, eligibility and contention evidence. Record all 13 approved profiles and the exact-head CI results. Keep owner staging acceptance pending until the staging checklist is signed off. The connected GitHub integration could not read the private PAC Roadmap. [PAC Roadmap](https://github.com/users/thunder175/projects/2)
