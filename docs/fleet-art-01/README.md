# FLEET-ART-01 — Fleet profile artwork

## Staff workflow

Open **Staff → Fleet Management → Fleet Types**. The Profile Artwork column shows a thumbnail and whether it is a packaged default, a custom upload, or unavailable. Authorized Fleet Types managers can choose **Actions → Manage Profile Artwork** on any type, including retired/heritage types.

* Inspect the effective and packaged images, download either PNG master, and see the last editor and timestamp.
* Select a PNG, WebP or JPEG. The proposed image, dimensions and transparency status are displayed before anything changes. The recommended source is a 1536 × 1024 transparent PNG. Opaque backgrounds are retained, not automatically removed.
* Select **Upload and Apply** to publish. The original canvas is proportionally fitted onto a 1536 × 1024 transparent master without cropping, trimming or distortion. Smaller 480 × 320 and 960 × 640 WebP derivatives are produced automatically.
* **Restore Packaged Default** discards the active custom reference; if no default exists the action instead removes custom artwork. Legacy aircraft photo, aircraft attributes and liveries are separate and unchanged.

### Bulk upload

Choose **Bulk Upload Profile Artwork** at the top of Fleet Types. Select multiple files; names such as `B738F.png`, `B752F.png` and `B763F.png` are matched to exact aircraft type codes (case-insensitive). Unmatched files can be manually assigned. Review the existing and proposed art, transparency, and replacement status. A duplicate assignment, invalid image or unassigned file blocks confirmation; reassign or reselect the files to resolve it.

After confirming, each file is uploaded independently through the same validated endpoint. A conflicting edit or bad file cannot replace existing artwork, and failure does not undo other successful uploads. The results show each outcome and the applied/failed total. Reopen the review to retry unsuccessful files using current revisions.

## Storage and compatibility

Existing packaged images, checksums and legacy photo fields are unchanged. The catalogue API adds `profile_artwork` alongside its unchanged legacy `artwork` map. Both the active and Heritage catalogue resolve custom > packaged > neutral placeholder. URLs include a content revision; fresh requests immediately resolve the new artwork without requiring a deploy or cache purge. Missing or corrupted derivatives fall back to the packaged asset or placeholder.

The SQLite table `fleet_profile_artwork` contains the stable type-code association, revision, SHA-256 digests, master size, opacity flag and editor metadata. Asset files are stored outside the release in `PAC_DATA_DIR/fleet_artwork`. No brand-specific livery rules are imposed. The server defaults to 10 MiB uploads (override `PAC_FLEET_PROFILE_MAX_MB`, 1–25 MiB), limits decoding to 4096 px per side and 16 megapixels, rejects unsupported/animated files, and re-encodes sanitized raster images. Each revision has three content-addressed immutable assets. Identical artwork is deduplicated. Uploads require the existing Fleet Types management grant or Site Admin authority, same-origin session confirmation, and an optimistic revision check; changes are recorded in staff audit history.

Application backups and the Linux nightly/pre-deploy backup capture only the exact assets referenced by the database snapshot and verify their digests. Full restore verifies the referenced bytes before publishing the restored database. Older backups without this table migrate to an empty artwork override store and use the packaged defaults. Standalone updater protects the artwork directory and copies it to its pre-update backup, including when PAC_DATA_DIR is overridden. Superseded assets remain on disk intentionally (no automatic online deletion) so in-flight backups and responses cannot lose files; only current references are in application/nightly snapshots. An offline maintenance cleanup policy can be added separately if needed.

## Owner staging acceptance

1. Take a recoverable staging snapshot and deploy the PR's server package only to staging.
2. Confirm all existing active and heritage catalogue profiles are unchanged before uploading.
3. Upload a representative narrowbody image, check the preview, and verify the website catalogue after refresh.
4. Bulk upload differently sized aircraft with exact codes, assign an unmatched file manually, and confirm duplicate codes cannot be applied. Check per-file results.
5. Verify transparent margin proportions, correct variants, and that legacy photos are unchanged.
6. Verify access using a Fleet Types manager, an observer, an ordinary pilot and a signed-out visitor. Only authorized users may edit; public catalogue images remain accessible.
7. Restart the service, verify overrides, create and download a full backup, restore it into isolated staging, and verify the effective image and revision. Upgrade/restart once more and confirm the data directory is preserved. Restore packaged artwork and verify the pilot view returns to its default.
8. Confirm no change in fleet, financial, dispatch, cargo, flight, or ACARS behavior. Do not deploy to production until owner acceptance and all required CI checks pass.

## Automated checks

```sh
python tools/run_tests.py --no-ui
python tools/run_tests.py fleet_profile_artwork_browser ux_04_fleet_browser staff_fleet_browser
```

The new tests cover canvas preservation, input validation, access boundaries, stale edits, upload/restore and heritage/custom types, checksum fallback, backup reference integrity, and Chromium preview/assignment/confirmation/restore including mobile.
