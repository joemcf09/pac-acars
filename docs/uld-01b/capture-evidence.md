# ULD-01B · Existing warehouse freight investigation

## PAC7005 staging observations

The owner-authorized Cargo Integrity export from 29 December 2026 passed the archive checksum, SQLite integrity and row-count checks. The capture came after an administrative withdrawal. The actual seven-AWB selection order and preliminary release were not saved in the archive.

One five-AWB combination in the staged station records matches the reported 409 pieces, 79,848 lb net freight and 39.2% modeled aircraft cube usage. It reproduced 27 occupied main-deck positions, 7,144 lb of tare, 86,992 lb loaded and an empty lower deck. The other two AWBs from the same withdrawal batch reconcile to the reported 114,897 lb selection. The offline replay normalized two inconsistent archive aliases in memory and used the normal manifest validation. All 120 permutations of the five-AWB set matched those aggregates. Both orders of adding the remaining AWBs reproduced the position-envelope rejection for the owner-reported AWB.

The B747-400F PMC lower-deck envelope is 6,000 lb gross and 11.50 m³ per position in PAC. Two source groups on the rejected AWB modeled at 12.55 and 11.95 m³. They fit by gross weight and exceed the lower position cube limit. The current allocator fills the main deck first. With the reported five-AWB prefix, the rejected AWB encounters an oversized source group after using the last main positions. The failed trial leaves the prior preview visible.

A geometry-only comparison put lower-deck-sized groups in the holds first and placed all seven AWBs intact as source groups, with 30 main and nine lower positions. The trial modeled 10,324 lb of tare and 125,221 lb gross for 613 pieces. The projection omits evidence needed to decide whether those positions are valid for the original special cargo. The trial establishes a packing-order effect without authorizing a different placement or removing a marking.

## Correction gate

The version 1 snapshot replaces handling codes such as ECC and RMD with a generic value. It omits source-group DG declarations, packaging, dimensions and equipment type. Of 562 waiting native orders in the supplied capture, 430 have at least one redacted code. The capture cannot support a historical misclassification count or establish a safe inventory correction.

Version 2 of the Cargo Integrity projection retains allowlisted source-group packing fields and saved release evidence. The read-only classification audit distinguishes missing evidence from a recognizable generated-template signature. A template match is a candidate for provenance review. It confers no permission to change a shipment, reopen withdrawn inventory or alter historical NOTOCs.

On an owner-approved staging copy, capture a version 2 Cargo Integrity export and the seven-AWB selection order or preliminary response, if still available. Retain the original archive. Review generated-template provenance, protected or external custody and booking status before proposing any inventory correction. The actual PAC7005 before-and-after Human and Otto release tests and any historical correction remain gated on that evidence. The later ULD-01B brief authorizes controlled synthetic and workload checks in the meantime.

The private PAC Roadmap can record the projected replay as matched, with the exact-classification review and any correction pending the staging capture.
