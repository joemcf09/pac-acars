# AIRSPACE-01 validation

## Isolated staging fixture

The FAA issued A0060/26 for the Habana Flight Information Region from 14:35 UTC on December 28, 2026 through 14:00 UTC on December 29, 2026. The automated fixture uses those bounds and the local VATSpy MUFH geometry. It tests a western oceanic crossing from 22.2° N, 88° W to 23.3° N, 84.3° W and a clear comparison from 27° N, 85° W to 28° N, 79° W. No production policy is seeded from this notice. [FAA KICZ A0060/26](https://www.faa.gov/air_traffic/publications/us_restrictions/KICZ_NOTAM_A0060_26_MUFH.pdf)

The local Chromium run exercised the Staff library, MUFH map preview, draft preparation and impact preview without staging or installing navigation data. [Desktop screenshot](screenshots/desktop.png) · [Mobile screenshot](screenshots/mobile.png)

The isolated backend checks cover the initial 21 restrictions and overrides, idempotent migration, copied backup history, temporal revisions, expiration and hold behavior, overlapping rules, altitude uncertainty, exact segment intersection, Date Line holes, failed reference import and an Otto release that waits for an in-flight policy transaction before rejecting a newly restricted route.

## Performance

An in-process Cloud benchmark ran 300 assessments across 10 routes against the 21 migrated restrictions and a temporary MUFH entry in SQLite. It used published airport coordinates and a warmed spatial index. The run recorded 0.91 ms median, 2.97 ms at the 95th percentile and 68.5 ms maximum. This measures the policy assessment. Staff impact previews also read schedules and operations and have a separate bound of 100 records per route source.

The bundled offline library contains 1,499 reference records before the two PAC legacy custom polygons and any Staff-defined entries. It is read on demand in Staff and does not participate in ordinary flight assessment.

## Broader regression runs

The focused Otto loadsheet and NAV-01 browser flows passed. The full Chromium run encountered an Otto homepage assertion. The same missing arrivals caption reproduced on clean upstream `25b50b9` in a separate checkout. The desktop ACARS live-window test also exceeded its update-gap limit under concurrent local workloads. See the current GitHub checks for the CI results.

## Packaging

The native Linux candidate passed archive verification, unprivileged installation, fallback browser launch, duplicate engine protection, upgrade, and uninstall. The Windows installer/ZIP and Arch Linux package jobs passed on the initial draft revision. See the draft PR for checks on its latest revision.
