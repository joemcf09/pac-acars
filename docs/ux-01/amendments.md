# Fleet retirement and shared achievement artwork

## Airframes and type retirement

The earlier Staff Fleet filter used the individual airframe's status alone. A tail could store `Available` even when its aircraft type had been retired. Ordinary bookings already reject a retired type. The heritage exception uses a real tail of an active substitute type and applies the heritage type's operating limits. The retired type's own airframes do not become bookable through Heritage.

The roster now identifies **Airframe retired**, **Type retired**, and **Unknown aircraft type** independently of the recorded status field. The existing booking, live operation, protected AOG and optional ACMI commitment data keep affected tails visible and mark their existing commitment. The filter defaults to hiding other retired rows. Search and sort reuse the existing rows, including any unsaved edits. Saving an already retired row with its retirement setting selected preserves that status.

| Area | Existing eligibility and amendment treatment |
| --- | --- |
| Pilot bookings and Scheduled Operations Center | Ordinary booking rejects retired types. Dated schedules filter the type catalogue for eligible active types. The existing heritage path uses an eligible active tail. |
| Dispatch and maintenance | Existing bookings retain their flight and dispatch record. Existing inspections, write-ups and airframe statuses remain on their original records. Restoring a type leaves stored airframe retirement, maintenance and location unchanged. |
| Acquisition | Fleet Market offers are generated from its price catalogue and the presence of the type in the fleet definition. There is no retirement filter in that catalogue. The owner should decide separately whether acquisition of a retired type should be blocked. |
| Automated Ferry and missions | New automatic ferry purchases and ordinary mission generation use their existing type checks. Existing bookings and linked operational commitments remain visible where they already appear in the fleet snapshot. |
| ACMI airframes and substitutions | If the pending workstream supplies a dedicated commitment in the roster, the retirement filter retains the row. Commitment authority and assignment checks remain with that workstream. |
| Otto | No Staff Dispatch implementation was present in the upstream baseline. |

## Artwork management

Open a campaign's **Campaign Patch Artwork**, a relief briefing's **Relief mission artwork**, or a tour's **Tour badge artwork**. The shared relief and rotation medals have their own controls in **Relief Missions** and **Tours & Rotations**. Use **Upload custom artwork**, **Replace custom artwork**, or **Restore original artwork**. Download controls offer both the current graphic and the generated fallback.

The current image uses verified custom artwork first, then the campaign's saved original image when available, then generated artwork. If the generated image cannot load, the browser shows the PAC fallback. The campaign reward form shows the artwork source and opens the same editor. Saving rewards and starting pounds leaves the artwork references intact. Previously uploaded artwork takes effect through the same workflow.

Published campaign cards, the pilot homepage, earned patches, delivery receipts and supported relief and programme awards use the current artwork. Changing it updates the editor, matching artwork on the current page, and open tabs in the same browser session. Other browsers load the latest artwork when the view opens or the window regains focus.

| Source | Stable subject | Edit authority and pilot representation |
| --- | --- | --- |
| Cargo Campaign patch | Campaign ID | Site Administrator or existing Campaign Management capability. Active and archived campaign cards, earned campaign shelves and receipt projections reuse the same patch ID. Draft art stays private. |
| Individual relief mission | Persisted relief draft ID, carried by the mission briefing | Site Administrator or existing Relief Management capability. The briefing graphic is cosmetic. PAC has no per-mission earned relief patch. |
| Relief pilot medal | Existing `relief_10` achievement | Same Relief Management authority. Earned career medal uses the shared graphic without altering its flight threshold. |
| Tour medal | Existing `tour_<programme-id>` achievement | Existing Site Administrator programme authority. Draft art stays private. Published and retired tour badges retain their original award IDs and progress. |
| Rotation and Line pilot medals | Existing `rotation` and `rotations_5` achievements | Existing Site Administrator programme authority. These medals apply across rotations, so the workspace provides shared controls. No rotation-specific reward was created. |

Cargo Passport collections, the other aggregate career medals, event recognition and purchased Shop patches retain their existing presentation and editors. They have no requested matching Staff management workflow in this package.

The artwork store uses the Shop's content validation, original aspect ratio, metadata stripping, normalized WebP variants, immutable asset IDs, atomic publication, shared backup members and garbage collection. A small SQLite reference table links assets to established activity identifiers and protects assets still in use. An authorized cosmetic change updates only the corresponding reference and writes an audit event in the existing audit system. Existing reward rules, programme revisions, bookings and operational settlement stay in their own tables. The media endpoint checks whether artwork is published before serving it, verifies custom bytes and permits fallback to the saved original image. Normal deployment keeps the existing data volume and its Shop artwork directory.

For a future module, register its existing stable identifier, authoritative visibility resolver and current manage capability. Keep the module's award calculation independent. Use the shared editor with a module route and build the effective URL from the asset reference. Verify draft visibility, earned-record compatibility and garbage collection before adding a rollout entry.

## Browser evidence

- Fleet retirement [filtered](screenshots/fleet-retirement-filtered.jpg) and [with retired types included](screenshots/fleet-retirement-included.jpg).
- Artwork editors for [campaigns](screenshots/campaign-patch-artwork.jpg), [relief missions](screenshots/relief-artwork.jpg), [tours](screenshots/tour-badge-artwork.jpg) and [rotation medals](screenshots/rotation-badge-artwork.jpg).
