# FLEET-ART-01 — Fleet profile artwork

The public and pilot Fleet catalogue uses the effective profile image selected in Staff Fleet Types. The artwork manager treats each aircraft type code as a separate record. The existing **Photo** field and livery library use their existing workflows.

| Staff workspace | Screenshot |
| --- | --- |
| Single aircraft review on desktop | [Manage Profile Artwork](desktop-single.jpg) |
| Desktop batch review | [Bulk Upload Profile Artwork](desktop-bulk.jpg) |
| Single aircraft review on phone | [Image review](mobile-single.jpg) · [Upload and restore controls](mobile-actions.jpg) |

The screenshots use an isolated fixture. The proposed images are synthetic and the packaged thumbnails come from the repository. The GitHub Actions browser job also publishes fresh desktop and dark-theme phone screenshots, including the bulk result, in the `PAC-fleet-profile-artwork-staff-workflow` artifact.

## Staff workflow

1. Open **Staff → Fleet & Maintenance → Fleet Types**. The Profile Artwork column identifies custom uploads, packaged defaults and missing artwork. Scoped Fleet Managers can also open **Fleet & Maintenance → Fleet Types**.
2. Choose **Actions → Manage Profile Artwork** for a type. The dialog shows the effective artwork, the original packaged image when available, and the source, master dimensions, file size, and last Staff change when recorded.
3. Choose a PNG, WebP or JPEG source. A transparent 1536 × 1024 master makes it easy to maintain the original framing. Compare the processed preview to the current and packaged artwork. A warning appears for a fully opaque source.
4. Select **Upload and Apply**. Reload the Fleet page or reopen it to see the new artwork. Use **Download Current Artwork** or **Download Packaged Default** to save a PNG master.
5. Select **Restore Packaged Default** to switch back to the packaged image. If a type has no packaged image, **Remove Custom Artwork** returns it to the catalogue placeholder.

Use **Bulk Upload Profile Artwork** to select up to 16 images with a combined source size of at most 80 MB. With the default limit, each file can be up to 10 MB. A filename such as `B738F.png` matches the aircraft code regardless of letter case. For a file with another name, choose the aircraft type manually. Review current and proposed thumbnails, fix duplicate assignments, and explicitly skip any images you want to leave out. The confirmation applies the reviewed assignments. The results show applied, failed and skipped counts and a status for each reviewed row. If a profile changed since review, reopen the review before applying that row.

## Storage and recovery

- The app generates a 1536 × 1024 PNG, a 960 × 640 WebP and a 480 × 320 WebP. It fits and centers the entire source canvas, including its existing margins. It strips embedded metadata and preserves alpha. A source may have up to 4,096 pixels on either side and 16 megapixels in total. The optional `PAC_FLEET_ARTWORK_MAX_MB` environment setting supports 1 to 32 MB per source.
- Custom files live in `PAC_DATA_DIR/fleet_artwork`. The logbook records each type's current reference and the audit trail. Staff preview runs before publication. Applying checks the signed review and current reference. A completed three-file set is installed before its reference becomes visible. The app removes unreferenced prior sets after a successful change and checks for older incomplete sets on later artwork changes.
- The Fleet catalogue API keeps the existing `artwork` filename map for older clients. The website uses `profile_artwork` for effective, revisioned image URLs. Requests for a damaged, currently assigned revision redirect to packaged artwork where available. The redirect is uncached so a repaired bundle can be served again. The catalogue shows the existing placeholder when there is no packaged artwork.
- **Download a full backup**, Staff directory backups and Linux nightly and pre-upgrade backups retain referenced artwork and the logbook audit data. The Staff ZIP restore checks the artwork against its staged logbook. Offline recovery includes the persistent directory. The standalone updater copies the artwork into its pre-update backup and protects the local artwork path from program updates.
- Releases share `PAC_DATA_DIR`. A code rollback to a version before FLEET-ART-01 shows that release's packaged images. The saved artwork becomes available again when a compatible release uses the same data directory. Keep a current full backup if you plan to restore an older logbook snapshot, which can roll back Staff's artwork selections and audit history along with other data.
- The current system serves website profiles. Aircraft photographs, installers and livery files are managed separately.

## Owner staging checklist

Use a private staging data directory with a verified backup.

- [ ] Sign in as a Fleet Manager and as a regular pilot. Confirm the Fleet Manager has the artwork actions and the pilot can see only the catalogue artwork.
- [ ] Check the packaged defaults for all 13 stock codes. Try a narrowbody such as B738F, a widebody such as A306F or B744F, and a retired Heritage type such as B742F with a custom upload.
- [ ] Create a temporary custom aircraft type. Upload artwork, check the catalogue when it has an eligible airframe, then remove the upload and verify the placeholder.
- [ ] Review a bulk selection with one unmatched filename, one duplicate assignment and one invalid source. Apply only the intended files and compare the reported results.
- [ ] Compare the master before and after processing for a common-scale image with generous transparent margins. Verify the original margins and apparent aircraft size.
- [ ] Restart staging, apply a website code update using its existing writable data directory, then restore a full backup into an isolated directory. Check the custom artwork, source and Staff change details after each step.
- [ ] Confirm the separate **Photo** and livery-download actions. Confirm desktop and mobile Fleet cards, filters, aircraft details and locations.
- [ ] Review the artwork choice, livery markings and attribution before selecting any production replacements.

## Verification

The isolated regression exercises image contents and limits, type matching and review, publication conflicts, file-install failure, fallback after file damage, public visibility, actor and batch records, Staff ZIP restore, Linux backup, offline recovery, service restart and standalone update protection. The browser regression verifies the Staff workflow and catalogue on desktop and mobile. The existing UX-04 fleet browser suite covers catalogue filtering, details, locations and livery links.

An isolated Chromium session also bulk uploaded all 13 common-scale PNG masters from the supplied `PAC-Port-Fleet-Profiles.zip`. All 13 matched by filename and applied successfully. Each served PNG master contained the original RGBA pixels and the same alpha bounds. The supplied archive and images stay outside the release package.
