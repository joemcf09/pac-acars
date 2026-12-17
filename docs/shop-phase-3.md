# PAC Shop Phase 3 · traceability update

| Requirements | Phase 3 coverage |
|---|---|
| ART-01–05, ADM-09 | Full administrators upload and preview PNG, WebP and JPEG in Shop Management. Save a draft or publish to attach, replace or remove art. Audit revisions retain artwork IDs and original purchase records retain their own terms. |
| ART-06–10, ART-12–13, PIL-03–06 | The browser keeps generated art in the existing layout until a custom image loads. Shop cards, custom purchase confirmations, inventory, featured patches, pilot and directory profiles, shelf, badge and staff preview use shared helpers. Patch slots remain 96, 80, 64, 44, 40 and 22 CSS pixels. No custom patch mask. Frames have optional square portrait and 260:400 badge overlay slots separate from shop artwork. |
| ART-11 | The badge PNG stays 1296 × 1158. Up to three 52-pixel patches occupy the right end of the barcode row above the document label. Frames surround both faces using the transparent overlay or the existing frame colours. The generator uses same-origin art and rerenders generated patch SVG if a custom file is unavailable. |
| ART-14–15, NFR-05–07 | The persistent directory is PAC_DATA_DIR/shop_assets. Startup/manual backups, full ZIP export and deployment backups include the files. ZIP recovery checks hashes against the staged DB and installs immutable images before switching to its catalogue. Missing images fall back. Existing Pillow supports the pipeline. |

Uploads are limited to 10 MiB, 4096 pixels per axis and 16 million pixels total. Only still decoded images are accepted. Orientation is normalized, source metadata is stripped, and processed WebP variants preserve alpha and aspect ratio. Variants cap their long edge at 192, 480, 960 and 4096 pixels. Full-size files are retained for recovery and smaller files are used for display. Private previews require a staff session. The public route exposes only current published or retained retired artwork and caches immutable URLs for one day.

The authenticated cleanup endpoint is POST /api/staff/shop/artwork/cleanup with the same CSRF token as catalogue edits. It prunes unattached images after 24 hours. All revision references, including superseded and draft revisions, protect assets. To verify recovery, restore a matched SQLite backup and shop_assets directory into an isolated installation. Runtime fallback also covers absent assets from older archives.

Phase 4 adds comprehensive release and recovery verification. Test products and sample artwork are isolated fixtures.

## Phase 4A integration

The upstream baseline is 65afd797 and is already an ancestor of the accepted Phase 3 commit. Browser sign-ins now bind to the existing shop enrollment identity. Recycled IDs require a new sign-in, and removing a pilot revokes their badge credentials. Legacy associations without surviving evidence of earlier enrollment remain subject to the Phase 1 migration limits.

The shop artwork regression exercises the staff ZIP download and restore routes on a disposable installation. It compares catalogue, revision, ownership, wallet, audit and asset rows, checks the exact timed entitlement expiry, and verifies that the restored image returns at its original URL. The focused browser workflow also checks a missing image in the profile and exported badge.
