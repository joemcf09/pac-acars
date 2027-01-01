# PAC Planning API

PAC-INT-05 exposes planning data at `/api/planning/v1` for Airline Planning Studio and other authorized consumers. The authoritative specification is [OpenAPI 3.1, contract v1.0.0](../../contracts/pac-planning/v1/openapi.json). Its SHA-256 is `8480f77b4690b08e73c6fc700084b9c5736b3d0dc4245efdd1aa8b5e05ba4662`. The file includes schemas, synthetic response examples and conformance scenarios. Provider and consumer revisions must use the identical file.

## Administer credentials

An active Site Administrator or CEO can open **Staff → Administration → Planning API**. Site & Rules also links to the workspace. The API is disabled on a new installation.

1. Enable the API and choose **Create API key**.
2. Enter a service name and an optional description and expiration. Select **Manifest** and the datasets the client needs. Each additional scope grants access to its listed datasets.
3. Copy the issued key into the planning client's secret store before closing the dialog. **Test connectivity** uses the new key against the Planning API. Configure the consumer with the PAC URL shown in the workspace. For a network-only APS import, choose Manifest, Organization, Airports, Fleet, Routes, Schedules, and Flight-number policy. Include Rotations if needed. The key only needs historical aggregate scopes when the consumer uses those reports.
4. Use **Edit** to change metadata, scopes or expiration. **Disable** pauses a credential, **Rotate** issues a new secret and invalidates the prior one, and **Revoke** permanently invalidates it. Enable or issue separate keys for separate consumers so that their scopes, snapshots and usage are distinct.

The workspace shows the last 100 management events and service request counters. Credential usage updates at most once per minute per credential. The source is a masked IPv4 /24 or IPv6 /56 network, derived from PAC's trusted client-address configuration. Usage sampling yields to a busy database writer. Request counters reset when the process restarts.

## Connect APS or another client

Use HTTPS, put the key in the `Authorization` header and keep it out of URLs, request logging and trace exports. The base URL and key belong in separate consumer settings. The paths in manifest capabilities are relative to `/api/planning/v1`.

```sh
curl -fsS -H 'Authorization: Bearer YOUR_PLANNING_API_KEY' \
  https://YOUR-PAC-HOST/api/planning/v1/manifest

curl -fsS -H 'Authorization: Bearer YOUR_PLANNING_API_KEY' \
  'https://YOUR-PAC-HOST/api/planning/v1/fleet/airframes?snapshot_id=YOUR_SNAPSHOT_ID&limit=200'

curl -fsS -H 'Authorization: Bearer YOUR_PLANNING_API_KEY' \
  'https://YOUR-PAC-HOST/api/planning/v1/operations-aggregates?snapshot_id=YOUR_SNAPSHOT_ID&from=2027-01-01&to=2027-01-08'
```

1. Request the manifest. Check the contract version and each capability's status, scope and dataset schema version. An available dataset can contain zero records. Unauthorized and unavailable counts are null.
2. Use the manifest's `snapshot_id` on every data request. Keep page size and dates fixed while following `next_cursor`. An opaque cursor is usable only for the exact dataset, snapshot, size and dates that produced it.
3. Validate pages before staging them. Verify `snapshot_id`, `source_revision` and `generated_at` match the manifest. Use the installation ID, dataset and source ID as the external identity within your owning organization.
4. Review unresolved references and partial coverage before applying changes. A missing record is insufficient evidence of deletion. Refresh with a new manifest and stage it separately from previously approved baselines and projects.

## Dataset catalogue

| Endpoint below `/api/planning/v1` | Credential scope | Source and coverage |
| --- | --- | --- |
| `/manifest` | `planning:manifest` | Contract and platform identifiers, installation and organization IDs, consistency token, expiry and all 16 capability statuses. |
| `/organization` | `planning:organization` | PAC identity, filing designator, callsign, USD cost basis and supported operating models. Unconfigured location, timezone, display units and branding link are null. |
| `/airports` | `planning:airports` | PAC airport catalogue with ICAO/IATA, coordinates, elevation and available airport timezones. |
| `/stations` | `planning:stations` | Founding and opened hubs, closed hub history, active network stations and configured cargo stations. Modeled warehouse capacity is supplemental to the station role. |
| `/fleet/types` | `planning:fleet` | PAC catalogue type codes, sourced weights and fuel capacities, nominal range and configured minimum runway. Unknown configurations and specialized payload-range observations remain unavailable. |
| `/fleet/subfleets` | `planning:fleet` | One derived subfleet per catalogue type using PAC's division assignment. Its ID survives division changes. |
| `/fleet/airframes` | `planning:fleet` | Stable asset ID, registration, type, usage, ownership, last recorded station and stored availability. Human bookings with no durable position signal remain unknown. Otto airborne and arrival evidence is from persisted flight state. |
| `/routes` | `planning:routes` | Directional legacy catalogue and published SOC sectors with origin, destination and published eligibility. Legacy catalogue entries are inactive in SOC mode. |
| `/schedules` | `planning:schedules` | Published Basic and Advanced SOC services, including stored suspensions and dated exceptions, plus flexible legacy service definitions in Legacy mode. |
| `/schedule-groups` | `planning:schedules` | Group names on published SOC services. A rename creates a new derived group identity because PAC stores no independent group ID. |
| `/rotations` | `planning:rotations` | Published SOC templates, recurrence and preferred aircraft. Drafts, pilot tours and actual flight activity are outside this projection. |
| `/flight-number-policy` | `planning:numbering` | Configured SOC blocks, inclusive bounds, reservations, parity and designated positioning block. The implicit positioning fallback depends on operational occupancy and is excluded. |
| `/economics` | `planning:economics` | Configured manual and airport fuel assumptions, the retained market benchmark, handling and fleet operating rate assumptions. Per-tail lease terms and private commercial records are excluded. |
| `/maintenance` | `planning:maintenance` | Stored maintenance restrictions, applicable checks and planned work orders. Remaining hours/cycles use recorded baselines. An order's scheduled end is a planned window. |
| `/cargo-aggregates` | `planning:cargo-aggregates` | Daily retained order receipts, unique deliveries and sector movements. Current waiting stock from the captured history cohort is available on the observation date. |
| `/operations-aggregates` | `planning:operations-aggregates` | Daily lane/type counts from accepted human PIREPs, completed Otto flights and automated ferry operations. Money totals also require `planning:economics`. |
| `/airspace` | `planning:airspace` | PAC policy with geometry matching a shipped, redistributable reference. Disabled airspace policy is unavailable. Policies without qualifying geometry are omitted with a partial warning. |

Units follow the OpenAPI specification. Mass is kg, runway length is metres, elevation is feet, distance is nautical miles, and block time is minutes. Economic values use exact decimal strings with an explicit denominator, including USD per US gallon, USD per kg, USD per block hour, and kg per hour for the PAC fuel burn rate. PAC's USD currency reflects the operating model. The website build can set `PAC_RELEASE_VERSION` to its release identifier.

Basic services have null fixed clocks and offsets. Advanced services expose weekday-specific flight numbers as separate stable service IDs using PAC's underlying service ID and ISO weekday. Renumbering retains the weekday's identity. Advanced UTC arrival is derived from the stored departure and block duration. Arrival in airport-local definitions remains null because a single clock can vary with date and DST. Published Advanced services with negative departure offsets are omitted with a warning because v1.0.0 requires nonnegative departure offsets. A future revision is projected when there is no currently effective revision. A published upcoming amendment to an existing service remains outside the current projection until it takes effect.

The history projection covers up to 180 UTC dates, including the current day through snapshot creation. The aggregate requests require both dates, with an inclusive start and exclusive end over at most 90 days. Results are daily buckets. Requested dates outside the captured window produce a partial warning. Cargo uses shipment-scale weight before aircraft ULD tare, so sector movements may count one shipment on several legs while unique deliveries count the earliest currently accepted retained delivery once. Historical stock reconstruction, installed capacity, volume, unrecorded cargo and ULD tare are outside aggregate coverage. Operations' `combined` population is human plus Otto, with automated ferries in `unknown`. Avoid adding component rows to combined rows. Net payload and cross-source cancellations are null where the retained evidence does not support that measurement.

PAC reads the network before its historical aggregates. If an aggregate exceeds the snapshot's time, SQLite work, row or memory budget, the manifest marks that dataset **Unavailable** and keeps the network and any successfully captured history from the same read transaction. This status represents missing evidence for that capture. An authorized, available dataset with zero records represents an empty result. Staff request counters distinguish history omissions, capture capacity, network capture limits, and source read failures.

## Snapshot, security and limits

GET retrieval opens SQLite with `mode=ro` and `query_only`, uses explicit projections, and closes the transaction after materialization. The immutable response pages come from bounded memory. PAC's separately stored settings and fleet override files must keep the same identity throughout capture. If either changes, the client gets a snapshot mismatch and can rediscover. Credential verifiers, sampled last-used metadata and the management audit are the only Planning API database writes. Existing operational endpoints do not accept the dedicated bearer credential.

| Limit | Value |
| --- | --- |
| Page size | 200 default, 1–500 allowed, further bounded to 640 KiB per JSON page |
| Query string and Staff body | 2 KiB query, 4 KiB Staff JSON |
| History window | 90 UTC days per aggregate query, 180 captured dates |
| Snapshot lifetime | 15 minutes from capture, per PAC process |
| Snapshot memory | 8 MiB per capture, 32 MiB retained, 12 active snapshots total and three per credential |
| Snapshot work | One simultaneous capture; bounded SQLite VM steps, elapsed time, projected records and record size |
| Request concurrency | Four simultaneous Planning API requests |
| Request rate | 600/min per process, 240/min per credential, six manifest requests/min per credential, 20 failed authentications/min per source address |

A server restart invalidates in-memory snapshots. Use the standard single-process PAC service, or route a traversal consistently to the process that created the snapshot. Cache pressure returns 503 without evicting valid snapshots. A rotated key, edited credential or changed service enablement requires fresh discovery. Credential verifiers are generated from high-entropy secrets, stored as one-way digests and never returned. Rotation, expiration, disablement and revocation are checked on each request. The staging copy scrub removes Planning credentials and replaces its installation ID.

Response and error bodies follow the shared schemas and use `Cache-Control: no-store`.

| HTTP | Code and client action |
| --- | --- |
| 400 | `invalid_request` or `invalid_cursor`. Correct the parameters or start the traversal with an empty cursor. |
| 401 | `invalid_token`. Check the credential's issuance, expiration and enablement. |
| 403 | `insufficient_scope`. Check dataset scopes, snapshot ownership and HTTPS. |
| 404 | `dataset_unavailable`. Check manifest capabilities. |
| 409 | `snapshot_mismatch`. Discard the staged traversal and discover again. |
| 410 | `snapshot_expired`. Discard the staged traversal and discover again. |
| 429 | `rate_limited`. Wait for the `Retry-After` interval. |
| 500 | `internal_error`. Record the sanitized response and contact the PAC administrator. |
| 503 | `service_unavailable`. Check service availability and use bounded retry with backoff. |

## Isolated fixture and release acceptance

For a production HTTPS error or a proxy change, use the [HTTPS ingress verification and rollout guide](https-ingress.md).

Run the fixture in a fresh local data directory. It binds to loopback and enables the loopback-only HTTP exception. Set up the synthetic Staff account in the browser, enable the API and issue a scoped key in the workspace. For acceptance across machines, use isolated HTTPS ingress. The production service requires its normal trusted HTTPS proxy configuration. The shipped Caddy configuration excludes Planning API access URLs from request logs and keeps credential-header redaction enabled. On another proxy, configure equivalent request logging protection before enabling the API.

```sh
python tools/planning_fixture.py --data-dir ./isolated-planning-data --port 5058
python tools/run_tests.py planning_ deploy_package
python tools/benchmark_planning_api.py --data-root ./benchmark-data --airframes 300 --routes 1000
python tools/benchmark_planning_api.py --data-root ./benchmark-data --airframes 500 --routes 3000
```

- [ ] Verify the shared checksum and approve the provider's data coverage.
- [ ] Review Staff issuance, rotation, revocation and denied requests in the browser.
- [ ] Review worker-load results, operational-state equality and the isolated website package upgrade.
- [ ] Confirm all required CI checks, including Linux and Windows ACARS packaging.
- [ ] Run APS-INT-04 against the isolated PAC fixture. Review the initial baseline, idempotent refresh, prior project preservation and rejection of invalid responses.
- [ ] Authorize any production rollout separately and verify the live proxy's HTTPS and logging configuration before enabling the feature.

v1 clients should accept additive fields without changing the meaning of existing fields. Unsupported major API or dataset schema versions require a coordinated implementation change. Agreement on any shared contract change must precede changing the checksum or the file.
