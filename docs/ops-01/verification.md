# OPS-01 verification

Implemented against upstream main at `9783a4ab9e6f60eab8bc725f793c4274159f4b5a`. Tests use isolated SQLite data, a local browser and synthetic flight and cargo records.

## Verification scope

- Focused backend coverage exercises the disabled default, authorized activation and grace, release on deadline, UTC holds and extensions, prospective validity, repeated evaluation, restart protection, checkpoints, pending PIREPs, legacy and SOC deadlines, Otto exclusion, grounded aircraft, persistent cargo, Interline custody deferral and concurrent attempts. Wallet, treasury, PIREP and operating effects are compared before and after an automatic release in the isolated fixture.
- Booking contention uses separate sessions and SQLite connections for a concurrent ACARS start, manual release, pilot cancellation, staff extension or second worker. The existing ACARS and SOC regression suites exercise the recorder, flight filing, cargo and schedule paths in more depth. The Interline test simulates a reconciled receipt. It does not send a live partner request.
- Chromium exercises configuration preview and activation, booking search and filtering, a reviewed extension, intervention history, incident form, My Bids and protected flight display. The screenshots use the same synthetic leg on baseline and candidate.
- The Linux client package passed the repository's portable package installation, startup, upgrade and uninstall check. Windows installer and portable ZIP results are reported by the PR's Windows job. No client protocol or binary changes are required.
- The PAC deploy packager built a 38.6 MB server archive. The production deployment script installed it in isolated fresh and upgraded layouts. Waitress answered `/up` after installation and restart. The upgraded fixture retained four pre-existing bookings, the recovery checkpoint and a pending PIREP. Staff saw the disabled policy and the preview correctly classified all four bookings without changing them. After running the bundled mission worker, both `/up` and `/healthz` returned 200. The packaged CSS also returned 200. Production and live partner systems were outside this validation.

## Synthetic measurements

Fixture with 150 held bookings, 5,000 historical PIREPs, 50 persistent AWB reservations and one synthetic origin station. Eight sampled HTTP requests per endpoint in-process on the Cloud executor. SQLite 3.53.1. These results characterize the fixture, not production capacity.

| Check | Measured |
| --- | --- |
| Staff Flight Support API | 234.19 ms median, 450.65 ms max, at most 1,223 SQL statements |
| My Bids lifecycle API | 16.55 ms median, 39.99 ms max, at most 7 SQL statements |
| Worker evaluation and release | 1,546.70 ms, 2,199 SQL statements, 48 evaluated, 38 expired, 10 protected |
| Selected metadata storage | 32 KiB for the active expiry table, its candidate index, the policy/health/Discord tables and the expiration-history index in this fixture |

SQLite used an indexed range search on `booking_expiry_due` and a primary-key booking lookup. The worker does not scan historical bookings or raw telemetry. The staff desk projects every current booking for sorting and counters, then displays 20 per page. The fixture is small enough for this implementation. Check performance with the owner's staging snapshot before activating.

## Screenshots

| View | Baseline | Candidate |
| --- | --- | --- |
| Staff Flight Support | [Before](screenshots/before-flight-support.png) | [After](screenshots/after-flight-support.png) |
| My Bids | [Before](screenshots/before-my-bids.png) | [After](screenshots/after-my-bids.png) |
| Mobile and dark theme | | [Flight Support](screenshots/flight-support-mobile-dark.png), [Protected flight in My Bids](screenshots/my-bids-protected-mobile-dark.png) |
