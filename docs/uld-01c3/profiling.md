# ULD-01C.3 initial computational profile

Upstream main was `6cf2d2394c639dd006d243e9174c71f5c92d91b7`. The unmodified ULD-01C.2 oracle was `615bf052043b797c768c72072fb4759cf2b3fc92`. The initial profiling runs used the generated, frozen warehouse inputs from ULD-01C.2, the same B747-8F and route, and one pinned Cloud CPU. These are instrumented samples. The final acceptance uses separate matched latency samples. Main uses its original handling evidence for the same commercial fixtures.

| Rank by special-handling cumulative cost | Oracle function or phase | Calls | Exclusive CPU-profile time | Cumulative profile time |
|---|---|---:|---:|---:|
| 1 | `attach_transfers`, including packing and manifest reconstruction | 640 | 0.375 s | 5.534 s |
| 2 | `deepcopy`, including recursive copy work | 716,976 | 1.890 s | 3.516 s |
| 3 | `inspect`, AWB and unit validation | 2,711 | 0.167 s | 0.320 s |
| 4 | `raw_decode`, loading and parsing source records | 1,281 | 0.136 s | 0.136 s |
| 5 | `_existing`, grouped occupied-position lookup and fit | 978 | 0.014 s | 0.069 s |
| 6 | `timeline`, shipment paperwork | 53 | 0.005 s | 0.061 s |
| 7 | `assess`, compatibility handling evidence | 458 | 0.016 s | 0.024 s |

Parent and child cumulative times overlap. The full ranked call tables include candidate preparation, placement strategy and hold/position limits, piece allocation, remaining room, dispatch validation and source serialization. In this B747-8F case the optional balance-movement routine consumed under 1 ms. There were three SELECT statements in each arm.

At 640 special-handling candidates, main accepted 45 AWBs after 79 builds and the oracle accepted 53 AWBs after 640. Its classifications made more legal layouts available, so evaluating more candidates can be legitimate. The copy and paperwork costs apply even when a trial is rejected and are separable from deciding which legal load to accept. In the 320-electronics profile, both revisions accepted 56 AWBs. Main spent 3.015 s CPU and the oracle spent 4.199 s, with 729,677 and 730,658 deepcopy calls respectively. The fixed-size matched-freight result isolates overhead in addition to the special-handling workload.
