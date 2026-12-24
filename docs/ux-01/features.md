# Feature configuration inventory

Application settings merge defaults with the private settings file. A saved value wins over its default unless a module's resolver supplies another rule. Existing dedicated workflows remain authoritative for settings that require credentials, eligibility checks, or a multi-step transition.

| Setting and source | Default and effective resolution | Management, impact and persistence |
| --- | --- | --- |
| `auto_ferry_enabled` | On, evaluated by existing ferry rules | Direct. Governs new quotes and confirmations. Existing ferry records are preserved. Cost, maximum legs and technical-stop preferences remain in Automated Operations. |
| `shop_enabled` | On, `shop._enabled` | Direct. Governs new purchases and leaves ownership and financial history intact. Catalogue administration stays available. |
| `cargo_orders_enabled` | On, `cargo_orders.rules` | Direct. Governs stocking of new customer orders. Existing freight and reservations retain their lifecycle. |
| `cargo_intermediate_rollover_enabled` | On, existing cargo transfer rules | Direct. Governs eligibility for competing-carrier onward transfer after a verified arrival. Existing custody and AWBs remain persisted. |
| `volumetric_loading`, `directional_cargo_demand` | Both off. Directional demand requires effective volumetric loading. | Direct. A new directional activation requires volumetric loading. Disable directional demand before volumetric loading. Existing booking and cargo records are preserved. |
| SOC mode and departure policy | Legacy mode in SQLite, named policy in settings. Saved booking window takes precedence over the environment fallback. | Controlled workflow. Protected CEO plus Site Administrator, current mode revision, readiness, confirmation and SOC audit. Existing bookings keep their original workflow. |
| ACMI administration and commercial rate settings | `acmi_enabled` is true only for an explicit Boolean true. It defaults off. | Read-only here at the baseline. The pending dedicated toggle owns authorization, confirmation, persistence and audit. Commercial rate settings are private. |
| Interline Bridge and group/PRA handoff | Disabled unless configured. Effective network operation depends on existing endpoint and credential checks. | Existing integration workflow. Keep endpoint and credential fields within their original interface and authority. |
| Hoppie, SimBrief, mail, Discord, SayIntentions | Hoppie environment code takes precedence. SimBrief has existing server key resolution. Mail and integrations require their existing credentials and settings. | Existing integration workflows or server management. Credentials stay outside the registry. Discord bot operation also depends on the separately installed service. |
| Fuel policy and aircraft inventory settlement | Existing policy defaults to manual pricing. Inventory settlement defaults off. Provider status and fallbacks use the fuel service. | Controlled workflow. Preserve the fuel editor's validation, market prerequisites and seed confirmation. |
| Live Map, rank/rating/location rules, releases, conflict zones, mail automation, network logos, test pilot ID reuse | Existing settings defaults and module-specific checks. | Existing Site and Airline Rules workflow. These are publication, access, safety or operating policies with distinct fields and consequences. |
| `PAC_PUBLIC`, `PAC_STAGING`, server bind, data paths, upload limits, worker deployment, external service credentials | Existing startup environment and service configuration. | Server-managed. Application startup values may require an operator restart. |
| FIN reporting, Tours & Rotations, OCC | Existing capability grants and per-module settings. | Existing management pages. There is no new global toggle. |
| Otto, Deployment Manager, extended ACMI, Demand Explorer, Investor Relations | Pending workstreams are not part of the branch baseline. | Register available pages when their implementation is present. Demand Explorer participation is a bounded profile in its own draft and is independent of the legacy directional demand switch. |

The direct controls use existing keys and atomic settings publication. Their dedicated endpoint checks current authority and serializes the revision check, persistence and audit with PAC's SQLite writer lock. The existing settings API remains usable by established clients and records changes to those same keys in the same audit.

The other activation-like controls already have distinct operational purposes and validation.

| Area | Existing controls and effective source | Authority and operation |
| --- | --- | --- |
| Automated Operations | `auto_ferry_max_legs`, cost multiplier, validated route preferences. Global repositioning also depends on Shop availability. | Site Administrator. Existing ferries retain their recorded aircraft, costs and itinerary. |
| Cargo inventory | Existing hub and station targets, manual restock, deadlines and reserved-inventory rules. | Site Administrator for policy and restock. Observer can inspect summary data. The stocker runs as it did before UX-01. |
| Aircraft and crew rules | Airframe and pilot location requirements default on. Ranks and type rating enforcement default off. Signed releases default on. Direct-entry checkrides and ground repositioning default on. | Existing Site & Rules controls remain with their simulation policy and legacy defaults. |
| Conflict zones | Default off. Existing configured zone rules and legal-area overrides supply the simulation's dispatch and review data. | Existing Site & Rules workflow validates activation and restricted-area edits. |
| Network logos and public map | Display switches default off. Existing branding assets and public visibility checks apply. | Site Administrator via the existing publishing controls. |
| Activity and account lifecycle | Activity enforcement, automatic inactive status and test pilot ID reuse default off. Existing date settings and role checks apply. | Existing staff actions. These affect account policy instead of operational feature availability. |
| OCC and Hoppie | PAC station access, polling and send permission remain under the existing per-station policy and communication grants. | Existing OCC and Hoppie authority checks. The registry exposes no logon code, session key or relay configuration. |
| Discord | Bot switch defaults off. Existing departure, arrival and recap options default on when their integration is configured. | Existing integration setup for eligible staff. The externally managed bot service and credentials remain separate. |
| Scheduled worker and deployment settings | Services and feature prerequisites depend on the installed server runtime. `PAC_STAGING` defaults off and is resolved from the process environment. | Operator-managed. Review actual process configuration before restart, and keep the deployment workflow separate. |
