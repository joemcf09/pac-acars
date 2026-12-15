# Website display identity

An existing PAC install requires no action. The shipped `static/index.html` owns the PAC defaults.
The website normally serves that file directly at both `/` and `/static/index.html`. There is no
browser configuration request, staff control, new cookie, database migration or deployment step.

## Ownership and precedence

A trusted operator can exercise the display boundary in a disposable test installation. The only
optional input is `display_identity.json` directly under the existing `PAC_DATA_DIR` (normally
`data/`). Keep it out of version control. Use synthetic labels only. Other content, artwork,
canonical links, social cards and operational integrations still identify PAC.

Each worker reads the optional file once at startup. A complete valid file overrides only the
following text in the website shell. With no file, the original PAC document wins. A missing or
invalid field invalidates the whole override. The application never writes or repairs this file.

| Field | PAC display default | Use |
|---|---|---|
| `displayName` | Pagani Air Cargo | Open Graph site name, Organization name in JSON-LD, header wordmark alt text and the header link label with ` home` appended |
| `metaTitle` | Pagani Air Cargo · Virtual Cargo Airline for MSFS & X-Plane | Document title |

The existing `site.json` editor and `va.DEFAULT_SITE` continue to own home-page copy.
Preferences, permissions, pilot identifiers, flight codes, applications and desktop ACARS remain
independent. No identifier is inferred from a display label.

## Synthetic example

```json
{
  "schemaVersion": 1,
  "presentationApi": 1,
  "revision": 1,
  "id": "fixture-one",
  "displayName": "Fixture \"Élan\" & Partners",
  "metaTitle": "Fixture's browser title · A & B"
}
```

All six keys are required and unique. Only these keys are supported. Use a regular UTF-8 JSON
file of at most 32 KiB. Symlinks are rejected. Both version numbers must be integer 1. Increment
the positive integer revision (maximum 2147483647) for each edit. There is no revision history.
The id matches `[a-z][a-z0-9-]{0,31}` except reserved `pac` and `pac-default`. It never selects a path.
Use 1–64 printable characters for the name and 1–110 for the title. No outer whitespace, angle
brackets, control or formatting characters, staging marker `pac-test-banner`, `://` or leading
`//`, `javascript:` or `data:`. Quotes, ampersands and printable Unicode are supported.
No HTML, CSS, scripts, links, images or paths can be configured as resources.

## Resolution and recovery

On opt-in, the worker verifies the existing logo, both wordmarks, favicon and share image are
nonempty regular files. It checks four unique shell fragments, escapes HTML and serializes the
Organization object as JSON. One immutable response per worker has an ETag derived from the
source, revision and result. Both existing URLs use this snapshot, including HEAD and conditional
GET. Staging still adds its marker. An incompatible source, unreadable manifest or missing image
disables customization and logs a generic warning. Repair missing original files from the same
release. The resolver cannot recreate artwork or detect removal after startup.

To test, install the file before starting all workers and use the normal unversioned URLs. Remove
or move it aside and restart all workers to restore PAC. An older release ignores the file. No
database or settings rollback is needed. Existing immutable versioned static URLs may remain in
browser caches. Keep test configuration separately, outside the release and backup allowlists.
The optional test path assumes both requests reach Flask.

## Extending the boundary

Review new slots separately with the content owner. Keep PAC literals in the original shell and
update reviewed fragments and characterization tests together. Reject ambiguous anchors, escape
per output context and verify both URLs, asset order, validators, staging, invalid fallback and
browser behavior. Never include operating settings or private data in the projection.
Run `python tools/run_tests.py display_identity` with the project's Chromium dependencies in an
isolated test checkout.
