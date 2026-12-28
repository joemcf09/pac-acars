# FSBuild releases and terminal reference

The FSBuild adapter supports the version 2.4.1 text layout represented by the supplied export. Revisions with compatible rows and consistent metadata can be staged. An unfamiliar layout requires its own verification. PAC ships without the files and works without a Navigraph subscription when an authorized alternative is used.

## AIRAC 2613 package review

PAC received 12 files. The header and three sidecars identify AIRAC **2613 revision 1**, effective **2026-12-24 through 2027-01-20**. The package notice names Navigraph and Jeppesen and limits the supplied entitlement to personal use. The source review read the package and checked row layouts, headers and consistency. It did not build an index or activate, share or display the reference. See the [Navigraph terms of service](https://navigraph.com/legal/terms-of-service).

| File | Nonempty source rows, including block markers where applicable | Reference |
| --- | ---: | --- |
| apts.txt | 15,848 | Airport names, positions and elevations, plus 39,889 embedded runway records |
| ints.txt | 311,945 | Named fixes with positions and source annotations |
| navs.txt | 7,904 | 4,880 VOR-family and 3,024 NDB records in the structural review |
| awys.txt | 105,353 | Ordered airway positions, class and available direction. These rows are not a count of connected segments. |
| sids.txt | 251,621 | Airport-scoped departure declarations, runway associations and transition or common legs |
| stars.txt | 212,490 | Airport-scoped arrival declarations, runway associations and transition or common legs |
| apps.txt | 425,028 | Airport-scoped approach/runway reference legs and source constraints |
| aptcomms.txt | 52,714 | Communications service, position, frequency and source attributes |
| msa.txt | 14,690 | Source bearings and altitude values, with optional radius |
| cycle.json, cycle_info.txt, change-log.txt | Three metadata files | Cycle, revision, validity dates, provider, notice and package change history |

The parser review observed 17 terminal paths without a recognizable common portion. It did not test proprietary graph closure, unique indexed counts, operational coverage, import resources, or release acceptance. The synthetic fixture exercises all 12 layouts, consistent metadata, airway sequencing and direction, airport inspection, alternate terminal variants and partial procedure handling.

## Activation and use

Prepare a ZIP with all 12 files from one revision. Use canonical filenames. Numbered download suffixes on the three sidecars are accepted after duplicate checks. In **Navigation Data**, select **FSBuild**, record the license and the written authorization reference covering hosted storage, Staff access, maps and reusable saved route data, then validate and stage. Review the authorization and exceptions before activating. Show each source date independently for a composite. An authorization reference records the Staff declaration and still requires the actual written terms. The supplied subscription export remains blocked for shared use.

Sid and STAR lookup uses airport, procedure identifier and available runway and transition qualifiers. A route can include a bare departure or arrival designator, `SID.TRANSITION` or `TRANSITION.STAR`. If branches remain ambiguous, select the appropriate variant. Inspect named and positioned legs before saving. An unresolved procedure can be explicitly deferred and recorded with the validated enroute geometry. A partial route is ineligible for default selection. Approach and sector-altitude data are reference only. Source heading, altitude or vector instructions are displayed where available. PAC does not fly or extrapolate those legs. The MSA adapter interprets altitude values as hundreds of feet and retains the supplied bearing without inferring an angular boundary. Names, frequencies and available runways are supplemental and do not take precedence over PAC operational airport settings.

The original FSBuild sequence and direction remain attached to linked airway records. Gaps, inconsistent direction and endpoints that lack a usable match are reported. Format familiarity and recency make FSBuild a candidate for a separately authorized evaluation. The open FlightGear snapshot remains useful for interoperability and map scale measurements. Its older positions and incomplete route resolution disqualify it as an unreviewed worldwide baseline. FAA NASR remains the measured regional candidate. [Source assessment](sources.md) · [Coverage and performance](coverage.md).
