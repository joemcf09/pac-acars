# PAC-INT-05 verification

The provider uses the shared OpenAPI 3.1 document, contract v1.0.0. SHA-256 `8480f77b4690b08e73c6fc700084b9c5736b3d0dc4245efdd1aa8b5e05ba4662`. The PAC copy has the same Git blob as the contract on the APS handoff branch.

## Acceptance evidence

- Provider conformance covers C01–C12 and the provider half of C14. The test validates the OpenAPI document, its embedded examples and actual response pages against the shared JSON Schemas.
- The isolated full retrieval compares every operational SQLite table before and after, excluding Planning API metadata and SQLite internals. A separate assertion verifies the projection connection rejects writes. A refresh following a source rename keeps the original airframe ID and updates the registration.
- Real Chromium exercises the Staff route, credential issuance, clipboard, authenticated manifest call, editing, disablement, enablement, rotation and revocation. Screenshots are taken after closing the one-time secret dialog. [Desktop](staff-credentials-desktop.png) · [Mobile](staff-credentials-mobile.png)
- A database initialized by upstream `01c1b52b5d7384ee0fb28e6adb897a1772f84ba2` upgraded in a disposable data directory. The existing airframe row survived, SQLite `integrity_check` returned `ok`, and the upgraded app passed `/up`. The deployment zip test verifies the shipped contract bytes and provider startup in public mode. The shipped Caddy config was adapted locally.
- C13 and the consumer half of C14 require APS-INT-04. The published APS handoff branch contains the shared contract, and the APS connector was unavailable for cross-application acceptance. PAC and APS interoperability remains unverified.

## Performance

Both fixtures ran on the isolated Linux cloud environment with SQLite WAL, 120 mixed SOC services, 2,000 accepted human PIREPs, 2,000 completed Otto flights and 25,000 cargo shipment/arrival pairs. PAC's Otto and cargo polling functions ran alongside a separate committing SQLite workload. The matched baseline samples came from immediately before the API requests. The figures are local observations under concurrent workload.

| Measurement | 300 airframes, 1,000 routes | 500 airframes, 3,000 routes |
| --- | ---: | ---: |
| Manifest and full snapshot capture | 1,162 ms | 1,043 ms |
| First fleet page / next page | 12.57 / 12.69 ms | 7.34 / 4.02 ms |
| First route page | 18.51 ms | 4.65 ms |
| First schedule page | 9.11 ms | 12.04 ms |
| Cargo aggregation within capture | 677 ms | 626 ms |
| Operations aggregation within capture | 79.78 ms | 67.39 ms |
| Cargo / operations first cached pages | 10.70 / 6.08 ms | 7.97 / 9.33 ms |
| Traced DB statements, manifest / cached page | 34 / 4 | 34 / 4 |
| Cached record budget used | 5.49 MiB | 6.83 MiB |
| Peak process RSS including the fixture and PAC | 157 MiB | 157 MiB |
| Median ordinary writer, baseline / concurrent | 5.78 / 10.35 ms | 6.53 / 9.07 ms |
| Median Otto/cargo polling pass, baseline / concurrent | 30.27 / 56.47 ms | 40.97 / 50.99 ms |

Neither successful run recorded worker errors. The manifest includes aggregate preparation only for authorized datasets. Limits protect the rest of PAC during peak load. Two exploratory runs under concurrent regression load hit the time budget before a snapshot could be issued. PAC returned a sanitized 503 and continued serving ordinary requests. The snapshot capture ceiling is four seconds, 22 million SQLite VM steps, 12,000 records per dataset and 8 MiB of projected record storage. Clients should follow the documented retry policy.

GitHub Actions runs the complete backend and real-browser suites along with Linux and Windows ACARS packaging. The PR records the final status of these checks and the outstanding owner acceptance items.
