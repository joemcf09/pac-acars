# Cockpit tablet: the dispatch release as JSON

A read-only JSON copy of a flight's dispatch release, for a cockpit tablet or EFB (an X-Plane or MSFS tablet, a phone
on the glareshield). It is made from the same release the printed paperwork shows (`/dispatch`, which pilots save as a
PDF), so the two always agree.

## Addresses

| | |
|---|---|
| `GET /api/tablet/release/current` | your booked flight's release |
| `GET /api/tablet/release/<flight>` | your latest release for that flight number, e.g. `/api/tablet/release/PAC9644`: the booked flight first, otherwise the most recent filed one |

## The key

- Each pilot makes a personal key on **Profile › Cockpit tablet** (Make a tablet key). The key is shown once; PAC keeps
  only its SHA-256 hash. Making a new key revokes the old one, and **Revoke key** turns it off.
- Send it as a header: `Authorization: Bearer pactab_...`. A key in the address is refused.
- A tablet key reads its own pilot's flights and nothing else: it can't sign in to the website, make keys or change
  anything. A PAC ACARS app key can't read these addresses either.
- Limits: 60 requests a minute per key; 20 wrong keys in 10 minutes from one address, then a short wait. Over a limit
  the answer is 429 with `Retry-After`.
- Errors are JSON, `{"error": "..."}`: 401 missing or wrong key, 404 no release for that flight, 429 too many requests.
- Browser-based EFBs on another origin may call it (CORS allows the `Authorization` header). Responses are `no-store`.

## Fields

Weights are pounds, times ISO 8601 UTC, numbers are numbers, and a missing value is `null`.

- `edition`: 1 for the release the captain first receives; it goes up each time a signed release is amended or reissued
  (a new SimBrief plan, a load-plan change, Request new edition). `updatedAt` is the last change.
- `flight.callsign` is the ATC callsign filed on VATSIM or IVAO (`PGI9644`).
- `weights` are the loadsheet's figures. `payload` equals the sum of `units[].weight`.
- `units` lists every loaded position in loading order: main deck front to back, then the lower holds forward to aft.
  `uld` is the unit's ID. `contents` is never shortened.
- `transfers` is Interline freight carried inside a unit (`unit`) for another airline at the destination; its weight is
  included in that unit's weight.
- `notoc.otherSpecialLoad` lists every unit with a special handling code other than general freight (GEN, ECC, COU,
  MAL), units holding dangerous goods included, and transfer freight with such a code (`"transfer": true`, `awb` is the
  transfer reference).

## Position names

- `M01`–`M30` (747-400F; other types have their own count) is PAC's main deck, numbered **front to back**: M01 is the
  most forward position, the highest number the most aft. PAC uses one position per row along the deck and does not
  mark left or right, so a position is not a Boeing station letter. Copy the units into an aircraft's own loader in
  that order.
- `L1`–`L9` are the lower-hold positions, numbered **forward to aft**, also without a left or right side. On the 777F,
  PAC's weight-and-balance data puts L1–L5 in the forward hold and L6–L10 in the aft hold.
- Small freighters use `FWD BULK` and `AFT BULK` for their lower holds.
