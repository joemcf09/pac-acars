# Staff managed tours and rotations

PAC stores Tours & Rotations in `logbook.db`. `operational_programme` reserves each stable ID, kind and mission series. `operational_programme_revision` stores complete terms, lifecycle state, display order, actor and timestamp; revisions are append-only except that a never-published draft may be deleted. `operational_programme_audit` records staff actions.

The first database initialization seeds the four legacy tours and 18 rotations from the Python seed definitions in `va.py`. The insert runs inside PAC's existing serialized database migration transaction. A populated catalogue is never reseeded, so restarts and restores retain staff edits. Database backups automatically include the catalogue. A new airline installation can replace the seed definitions before its first database initialization.

Full staff open **Tours & Rotations** from Staff → Settings. They can create drafts, preview generated PAC mission numbers and ordered sectors, publish, create revisions, duplicate, retire or delete an unused draft. Drafts are private. Pilots see only the latest published revision. Retired programmes remain available to historical progress and PIREP rendering, but cannot be booked. Publishing validates airports, current aircraft, sector capability and generated mission number collisions. A stale revision returns HTTP 409.

IDs and mission series are stable. Each mission number remains the identity used by bookings, PIREPs, completion awards and rotation lap reconstruction. A route change that would reinterpret a referenced sector is rejected; duplicate the programme under a new ID and series instead. Safe descriptive changes create new immutable revisions while preserving the published terms and historical mission numbers. Tours remain sequential, one-time completions; rotations remain ordered repeating laps. Failed, demo and rejected PIREPs retain their existing progress behavior.

An aircraft type removed or retired after publication does not erase programme history. Runtime leg generation omits types that are no longer flyable, allowing the programme to pause until a compatible type returns.
