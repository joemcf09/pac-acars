# Airspace reference releases

The two standalone archives are simulation reference data. They carry source, license, attribution, pinned release and retrieval date metadata. The application reads them locally and copies selected shapes into operational revisions.

| Archive | Source | Release | License |
| --- | --- | --- | --- |
| `natural-earth.json.gz` | Natural Earth Admin 0 Map Units at 1:50m | 5.1.2 tag | Public domain |
| `vatspy.json.gz` | VATSIM VATSpy Data Project contributors | v2613.1 | CC BY-SA 4.0 |

Retrieved December 28, 2026 UTC. The build tool normalizes identifiers, selects provenance fields, repairs source topology where necessary, combines duplicate components, cuts boundaries at the antimeridian, and compresses the resulting catalogue. Derived VATSpy data in this folder is distributed under CC BY-SA 4.0. The license applies to the VATSpy data archive and VATSpy-derived geographic snapshots. Refer to the [license text](VATSpy.LICENSE) and the [VATSpy release](https://github.com/vatsimnetwork/vatspy-data-project/tree/v2613.1).

Natural Earth reflects its cartographic map-unit conventions. Identifiers use an available ISO alpha-3 code or the Natural Earth map-unit code. The sources are the [pinned map-unit GeoJSON](https://github.com/nvkelso/natural-earth-vector/blob/v5.1.2/geojson/ne_50m_admin_0_map_units.geojson) and [Natural Earth's terms](https://www.naturalearthdata.com/about/terms-of-use/).

The VATSpy import keeps source names, aliases, oceanic flags and the count of contributing features. Four-letter records with a matching facility identifier are FIR candidates. Virtual or ambiguous sector identifiers are separated and labeled. Except for the Habana FIR identifier corroborated by FAA A0060/26, FIR identifiers and coverage have not been checked against official publications. A lookup outside a verified reference reports the dataset limitation through the coverage field. VATSpy data supports flight simulation and does not establish official boundaries.
