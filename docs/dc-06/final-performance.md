# DC-06 concurrent dispatch performance

A is upstream `a494a22bb4ad70fde1e4d939e24161356eb25b90`. B is the candidate `366b832082e02cf38e2d5b04a6ece64b5e41bd3d` with departure-backed cargo enabled. Both used isolated databases, the same tracked fleet and a synthetic warehouse of 1,000 or 100,000 active AWBs. KCVG started with 158 local AWBs in the fixed cases and 155 in the automatic cases.

At each inventory size, the four-AWB fixture ran 100 measured samples per arm twice, in A/B and then B/A order. The automatic fixture added 50 samples per arm with a different manifest when it captured spot cargo. Sequential booking reused the corresponding loadsheet. The six-operation mix ran a pilot loadsheet, Staff Otto loadsheet, a separate one-AWB pilot booking, ACARS live plus checkpoint requests, the automated Otto worker and the normal cargo stocking worker. Groups started on the same barrier, with booking cleanup outside the timed window. The clock advanced by a normal stocking interval every ten samples. The worker's station-visit result identifies actual stocking ticks. The archive includes HTTP status and elapsed time for database-busy attempts. Those attempts contribute to latency statistics.

The tables show A → B, in milliseconds. The runs report p99 for 100-sample groups. Active stocking subgroups have five or ten samples, so their nearest-rank p95 is the longest observed attempt. First capture was traced separately on clean inventory, twice with the pilot first and once with Otto first for each warehouse size. Query counts and writer phase measurements in the archive come from traced runs. The concurrent tests were left uninstrumented for SQL and use the application's measured Otto writer timings.

## Operational results

Quiet runs completed all 500 attempts and 50 actual stocking ticks per arm. Each arm approved 20 commercial releases per run and completed 340 automated transitions across its six runs. There were zero Otto or stock worker failures. Upstream had one HTTP 500 lock response on ACARS checkpoint at 100,000 AWBs, in an active stocking tick. It took 5,231 ms. The candidate recorded zero database-busy responses in the quiet runs.

At 100,000 AWBs in the two fixed-manifest passes, three-operation ACARS live p95 was 137 and 165 ms upstream versus 154 and 169 ms candidate. The earlier screening reported 207 versus 220 ms. With booking and actual worker activity also present, live p95 was 351 and 399 ms upstream versus 338 and 318 ms candidate. Six-operation booking p95 was 3,778 and 3,053 ms upstream versus 3,184 and 2,930 ms candidate. Checkpoint p95 was 3,578 and 2,831 ms upstream versus 2,988 and 2,577 ms candidate. The 100,000-AWB automatic run had 411 → 376 ms live p95, 2,796 → 2,861 ms booking p95 and 2,588 → 2,705 ms checkpoint p95. That run changed the load from 2,400 to 22,598 net lb.

Sequential four-AWB booking p95 was 203 → 200 ms and 193 → 281 ms at 100,000 AWBs, against 191 → 219 ms in the earlier screening. The 100,000-AWB sequential pilot loadsheet tail was slower in both fixed passes, 312 → 523 ms and 314 → 491 ms, and in the automatic pass, 290 → 502 ms. Fixed planning used the same four AWBs, 22,500 lb net and 23,770 lb gross, in both arms. At 1,000 AWBs the fixed sequential pilot p95 was 263 → 516 ms and 316 → 322 ms. The automatic low-inventory pilot p95 improved from 520 to 270 ms. The low-inventory result varied with run order.

The existing stock worker remains a bottleneck at 100,000 active AWBs. In the reverse-order fixed pass, median duration on real ticks was 3,047 → 2,941 ms. In the first pass it was 3,739 → 3,099 ms. A separate earlier 12-attempt pair ran while the host processed other replays. Each arm had one ACARS checkpoint lock error (HTTP 500) and one booking busy response (HTTP 503). Another instrumented pair measured an upstream stock writer hold of 8,557 ms through the start of COMMIT, with both busy responses, and a candidate hold of 3,778 ms with no failure in that run. This traces the shared warehouse writer as a source of multi-second lock waits under concurrent load. The candidate's capture transaction is timed separately below.

The benchmark records calling-thread CPU and process peak RSS. Fixed-run peak RSS was 207–225 MiB upstream and 212–232 MiB candidate across both sizes. The 100,000-AWB fixed runs measured 156–165 ms upstream ACARS live p95 thread CPU and 137–139 ms candidate. Active Otto writer wait p95 was 0–1 ms in those runs. A staging test should measure checkpoint and booking alongside actual stocking with the owner host's own storage and traffic.

## Per-run latency and first capture

**1,000 active AWBs, fixed loads, run 1**

| Operation | Median ms | p95 ms | p99 ms |
| --- | ---: | ---: | ---: |
| Sequential human planning | 174.46 → 215.1 | 263.04 → 516.27 | 431.06 → 674.18 |
| Sequential Otto planning | 23.9 → 24.72 | 42.54 → 61.73 | 57.33 → 145.15 |
| Sequential booking | 103.45 → 107.13 | 187.08 → 193.87 | 288.71 → 300.7 |
| Concurrent human planning | 207.84 → 209.54 | 335.03 → 472.38 | 383.47 → 1205.08 |
| Concurrent Otto planning | 58.46 → 56.83 | 114.5 → 125.12 | 137.91 → 696.02 |
| ACARS live alongside human and Otto planning | 87.11 → 97.31 | 177.07 → 284.46 | 234.47 → 687.73 |
| ACARS checkpoint alongside human and Otto planning | 61.45 → 64.08 | 121.49 → 161.99 | 213.13 → 531.16 |
| Human planning with six operations | 537.48 → 556.6 | 1126.71 → 800.1 | 1367.09 → 913.26 |
| Otto planning with six operations | 165.7 → 165.31 | 408.96 → 356 | 585.17 → 458.37 |
| Booking with six operations | 553.79 → 540.53 | 1296.4 → 984.03 | 1431.57 → 1376.2 |
| ACARS live with six operations | 181.31 → 184.79 | 312.08 → 339.83 | 561.47 → 410.98 |
| ACARS checkpoint with six operations | 113.11 → 118.67 | 923.94 → 848.33 | 1249.33 → 1305.67 |
| Otto worker during actual transition | 115.61 → 107.98 | 232.02 → 303.59 | — |
| Stocking worker and cadence polls | 149.5 → 159.99 | 918.96 → 963.39 | 1395.68 → 1274.99 |
| Stocking worker on active ticks | 991.76 → 1008.05 | 1522.2 → 1991.92 | — |
| Human planning on active stock ticks | 603.48 → 749.25 | 1150.98 → 960.18 | — |
| Otto planning on active stock ticks | 161.32 → 186.66 | 463.17 → 458.37 | — |
| Booking on active stock ticks | 1092.38 → 1068.47 | 1555.39 → 2100.58 | — |
| ACARS live on active stock ticks | 172.1 → 179.64 | 330.32 → 228.83 | — |
| ACARS checkpoint on active stock ticks | 890.69 → 867.54 | 1275.39 → 1848.54 | — |

Actual stocking ticks 10 → 10, Otto transitions 60 → 60, database-busy responses 0 → 0.
ACARS live thread CPU p95 132.86 → 165.74 ms, Otto writer wait p95 0 → 0 ms, peak process RSS 223 → 231.5 MiB.

**1,000 active AWBs, fixed loads, run 2**

| Operation | Median ms | p95 ms | p99 ms |
| --- | ---: | ---: | ---: |
| Sequential human planning | 180.77 → 169.94 | 315.99 → 321.84 | 397.15 → 432.01 |
| Sequential Otto planning | 24.81 → 24.56 | 50.23 → 46.25 | 65.57 → 202.93 |
| Sequential booking | 102.61 → 107.14 | 170.39 → 274.54 | 277.08 → 538.92 |
| Concurrent human planning | 204.2 → 192.22 | 389.39 → 371.33 | 541.9 → 519.43 |
| Concurrent Otto planning | 57.43 → 53.64 | 138.4 → 135.17 | 163.5 → 241.66 |
| ACARS live alongside human and Otto planning | 90.33 → 88.22 | 147.17 → 191.9 | 177.82 → 216.48 |
| ACARS checkpoint alongside human and Otto planning | 60.01 → 55.18 | 117.15 → 121.65 | 169.01 → 138.66 |
| Human planning with six operations | 557.12 → 511.82 | 897.04 → 824.48 | 1054.24 → 1020.15 |
| Otto planning with six operations | 171.89 → 155.25 | 337.64 → 341.9 | 484.66 → 431.3 |
| Booking with six operations | 552.31 → 520.97 | 1162.31 → 922.81 | 1349.17 → 1272.47 |
| ACARS live with six operations | 190.28 → 174.7 | 341.28 → 318.91 | 392.58 → 375.56 |
| ACARS checkpoint with six operations | 119.12 → 111.76 | 777.89 → 759.86 | 1081.44 → 1004.33 |
| Otto worker during actual transition | 129.75 → 121.19 | 304.95 → 206.21 | — |
| Stocking worker and cadence polls | 159.6 → 148.75 | 1042.26 → 783.36 | 1234.43 → 1163.8 |
| Stocking worker on active ticks | 1047.75 → 877.09 | 1347.54 → 1865.37 | — |
| Human planning on active stock ticks | 791.86 → 757.29 | 1054.24 → 1025.74 | — |
| Otto planning on active stock ticks | 225.27 → 150.28 | 601.87 → 300.37 | — |
| Booking on active stock ticks | 1124.8 → 955.19 | 1376.4 → 2063.09 | — |
| ACARS live on active stock ticks | 247.87 → 192.22 | 392.58 → 303.37 | — |
| ACARS checkpoint on active stock ticks | 813.37 → 819.68 | 1184.69 → 1680.11 | — |

Actual stocking ticks 10 → 10, Otto transitions 60 → 60, database-busy responses 0 → 0.
ACARS live thread CPU p95 130.39 → 150.98 ms, Otto writer wait p95 0 → 0 ms, peak process RSS 225.2 → 229 MiB.

**1,000 active AWBs, automatic loads, run 1**

| Operation | Median ms | p95 ms | p99 ms |
| --- | ---: | ---: | ---: |
| Sequential human planning | 173.42 → 152.83 | 520.08 → 270.36 | — |
| Sequential Otto planning | 56.01 → 56.28 | 126.44 → 87.41 | — |
| Sequential booking | 94.43 → 106.39 | 191.24 → 257.44 | — |
| Concurrent human planning | 240.15 → 231.2 | 423.97 → 348.48 | — |
| Concurrent Otto planning | 109.09 → 97.23 | 248.61 → 167.19 | — |
| ACARS live alongside human and Otto planning | 104.19 → 104.46 | 182.22 → 174.93 | — |
| ACARS checkpoint alongside human and Otto planning | 85.73 → 84.69 | 157.31 → 152.91 | — |
| Human planning with six operations | 590.74 → 481.62 | 782.75 → 759.68 | — |
| Otto planning with six operations | 252.08 → 234.68 | 440.34 → 438.46 | — |
| Booking with six operations | 580.5 → 464.22 | 988.68 → 925.27 | — |
| ACARS live with six operations | 213.23 → 175.5 | 322.41 → 302.64 | — |
| ACARS checkpoint with six operations | 125.49 → 110.04 | 726.17 → 694.51 | — |
| Otto worker during actual transition | 138.5 → 95.49 | 285.46 → 214.69 | — |
| Stocking worker and cadence polls | 177.19 → 138.7 | 922.71 → 833.41 | — |
| Stocking worker on active ticks | 922.71 → 833.41 | 1102.64 → 1389.41 | — |
| Human planning on active stock ticks | 782.75 → 759.68 | 1004.99 → 829.01 | — |
| Otto planning on active stock ticks | 277.64 → 428.41 | 393.78 → 442.88 | — |
| Booking on active stock ticks | 988.68 → 925.27 | 1192.41 → 1484.97 | — |
| ACARS live on active stock ticks | 212.71 → 192.65 | 259.42 → 315.4 | — |
| ACARS checkpoint on active stock ticks | 726.17 → 694.51 | 1047.24 → 1092.57 | — |

Actual stocking ticks 5 → 5, Otto transitions 50 → 50, database-busy responses 0 → 0.
ACARS live thread CPU p95 126.61 → 98.62 ms, Otto writer wait p95 0 → 0 ms, peak process RSS 198.2 → 185.1 MiB.

**100,000 active AWBs, fixed loads, run 1**

| Operation | Median ms | p95 ms | p99 ms |
| --- | ---: | ---: | ---: |
| Sequential human planning | 161.37 → 189.69 | 311.75 → 523.28 | 804.4 → 1108.63 |
| Sequential Otto planning | 25.02 → 25.47 | 46.81 → 63.64 | 55.13 → 187.72 |
| Sequential booking | 99.55 → 108.11 | 203.24 → 200.13 | 365.68 → 442.71 |
| Concurrent human planning | 212.06 → 208.9 | 448.55 → 438.71 | 927.81 → 547 |
| Concurrent Otto planning | 58.39 → 58.15 | 125.53 → 152.57 | 256.16 → 246.21 |
| ACARS live alongside human and Otto planning | 84.56 → 87.53 | 136.55 → 154.02 | 159.15 → 168.73 |
| ACARS checkpoint alongside human and Otto planning | 55.96 → 57.35 | 100.56 → 126.33 | 118.68 → 183.78 |
| Human planning with six operations | 513.38 → 500.71 | 1081.6 → 795.33 | 1526.95 → 966.31 |
| Otto planning with six operations | 163.23 → 153.44 | 514.57 → 334.9 | 713.97 → 419.19 |
| Booking with six operations | 527.24 → 510.36 | 3777.78 → 3183.51 | 4800.73 → 3676.52 |
| ACARS live with six operations | 178.34 → 161.16 | 350.53 → 338.36 | 919.85 → 387.95 |
| ACARS checkpoint with six operations | 105.07 → 105.67 | 3578.47 → 2987.72 | 4212.12 → 3398.06 |
| Otto worker during actual transition | 110.79 → 97.33 | 309.23 → 310.17 | — |
| Stocking worker and cadence polls | 152.78 → 157.16 | 3662.85 → 3063.44 | 4768.47 → 3510.46 |
| Stocking worker on active ticks | 3738.56 → 3099.16 | 5747.69 → 4162.13 | — |
| Human planning on active stock ticks | 643.49 → 588.89 | 1798.6 → 966.31 | — |
| Otto planning on active stock ticks | 194.67 → 146.93 | 1451.76 → 337.21 | — |
| Booking on active stock ticks | 3908.03 → 3191.49 | 6217.15 → 4194.48 | — |
| ACARS live on active stock ticks | 181.55 → 150.71 | 934.71 → 313.26 | — |
| ACARS checkpoint on active stock ticks | 3665.96 → 2996.05 | 5230.73 → 4123.45 | — |

Actual stocking ticks 10 → 10, Otto transitions 60 → 60, database-busy responses 1 → 0.
ACARS live thread CPU p95 164.52 → 137.18 ms, Otto writer wait p95 0 → 0 ms, peak process RSS 222 → 224.2 MiB.

**100,000 active AWBs, fixed loads, run 2**

| Operation | Median ms | p95 ms | p99 ms |
| --- | ---: | ---: | ---: |
| Sequential human planning | 183.58 → 217.06 | 314.22 → 490.83 | 354.89 → 853.04 |
| Sequential Otto planning | 24.94 → 27.69 | 48.1 → 66.26 | 91.88 → 139.14 |
| Sequential booking | 111.21 → 115.18 | 192.56 → 280.85 | 240.65 → 444.22 |
| Concurrent human planning | 217.51 → 225.84 | 377.22 → 517.4 | 562.74 → 537.58 |
| Concurrent Otto planning | 65.91 → 57.15 | 178.15 → 150.28 | 267.87 → 285.13 |
| ACARS live alongside human and Otto planning | 86.41 → 95.97 | 165.4 → 169.49 | 195.53 → 262.58 |
| ACARS checkpoint alongside human and Otto planning | 60.98 → 62.78 | 127.38 → 116.5 | 224.91 → 134.41 |
| Human planning with six operations | 547.54 → 481.87 | 836.98 → 895.98 | 1033.06 → 1039.13 |
| Otto planning with six operations | 177.57 → 142.3 | 383.05 → 297.36 | 490.68 → 583.9 |
| Booking with six operations | 548.47 → 514.84 | 3053.16 → 2929.53 | 3618.69 → 3136.66 |
| ACARS live with six operations | 182.8 → 160.4 | 398.85 → 318.49 | 465.07 → 525.93 |
| ACARS checkpoint with six operations | 106.87 → 98.39 | 2830.66 → 2577.3 | 3406.62 → 3036.75 |
| Otto worker during actual transition | 129.32 → 111.61 | 372.66 → 337.69 | — |
| Stocking worker and cadence polls | 156.74 → 133.54 | 2978.47 → 2896.34 | 3517.47 → 3101.43 |
| Stocking worker on active ticks | 3047.27 → 2940.84 | 3604.18 → 3709.31 | — |
| Human planning on active stock ticks | 655.03 → 509.74 | 1002.33 → 927.82 | — |
| Otto planning on active stock ticks | 262.91 → 217.78 | 490.68 → 583.9 | — |
| Booking on active stock ticks | 3112.72 → 2983.13 | 3690.59 → 3903.84 | — |
| ACARS live on active stock ticks | 201.07 → 185.38 | 313.69 → 609.49 | — |
| ACARS checkpoint on active stock ticks | 2939.02 → 2632.33 | 3435.02 → 3192.41 | — |

Actual stocking ticks 10 → 10, Otto transitions 60 → 60, database-busy responses 0 → 0.
ACARS live thread CPU p95 156.08 → 138.81 ms, Otto writer wait p95 0 → 1 ms, peak process RSS 206.9 → 212 MiB.

**100,000 active AWBs, automatic loads, run 1**

| Operation | Median ms | p95 ms | p99 ms |
| --- | ---: | ---: | ---: |
| Sequential human planning | 162 → 194.91 | 289.96 → 501.62 | — |
| Sequential Otto planning | 59.48 → 66.52 | 140.44 → 144.17 | — |
| Sequential booking | 92.71 → 139.21 | 177.42 → 240.04 | — |
| Concurrent human planning | 250.39 → 227.6 | 375.81 → 354.95 | — |
| Concurrent Otto planning | 101.22 → 96.03 | 202.27 → 195.54 | — |
| ACARS live alongside human and Otto planning | 105.99 → 95.02 | 145.89 → 165.31 | — |
| ACARS checkpoint alongside human and Otto planning | 73.53 → 107.08 | 132.78 → 194.28 | — |
| Human planning with six operations | 535.76 → 564.34 | 754.41 → 832.77 | — |
| Otto planning with six operations | 212.09 → 293.41 | 442.31 → 498.57 | — |
| Booking with six operations | 535.68 → 569.04 | 2796.42 → 2861.14 | — |
| ACARS live with six operations | 191.29 → 187.99 | 410.9 → 375.91 | — |
| ACARS checkpoint with six operations | 109.79 → 132.86 | 2587.67 → 2704.92 | — |
| Otto worker during actual transition | 113.4 → 86.5 | 322.61 → 325.84 | — |
| Stocking worker and cadence polls | 165.76 → 170.64 | 2706.88 → 2772.35 | — |
| Stocking worker on active ticks | 2706.88 → 2772.35 | 3301.32 → 3619.42 | — |
| Human planning on active stock ticks | 678.37 → 677.6 | 731.1 → 832.77 | — |
| Otto planning on active stock ticks | 234.7 → 300.94 | 343.53 → 350.98 | — |
| Booking on active stock ticks | 2796.42 → 2861.14 | 3342.49 → 3736.53 | — |
| ACARS live on active stock ticks | 173.75 → 184.59 | 255.54 → 194.61 | — |
| ACARS checkpoint on active stock ticks | 2587.67 → 2704.92 | 3264.1 → 3630.1 | — |

Actual stocking ticks 5 → 5, Otto transitions 50 → 50, database-busy responses 0 → 0.
ACARS live thread CPU p95 115.1 → 129.62 ms, Otto writer wait p95 0 → 1 ms, peak process RSS 206.7 → 202.9 MiB.

| Active AWBs | First operation | Arm | Request wall ms | Capture ms | SQL statements | Writer wait ms | BEGIN-to-end ms |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| 1,000 | human | A | 647.04 | 0.00 | 40 | 0.00 | 0.00 |
| 1,000 | human | B | 340.87 | 50.03 | 107 | 0.14 | 4.07 |
| 1,000 | otto | A | 171.11 | 0.00 | 42 | 0.00 | 0.00 |
| 1,000 | otto | B | 202.14 | 54.29 | 107 | 0.15 | 4.39 |
| 1,000 | human | A | 242.12 | 0.00 | 40 | 0.00 | 0.00 |
| 1,000 | human | B | 257.06 | 47.54 | 107 | 0.17 | 4.76 |
| 100,000 | human | A | 169.07 | 0.00 | 40 | 0.00 | 0.00 |
| 100,000 | human | B | 325.16 | 56.96 | 107 | 0.20 | 6.10 |
| 100,000 | otto | A | 102.55 | 0.00 | 42 | 0.00 | 0.00 |
| 100,000 | otto | B | 136.43 | 51.09 | 107 | 0.17 | 6.40 |
| 100,000 | human | A | 191.01 | 0.00 | 40 | 0.00 | 0.00 |
| 100,000 | human | B | 211.09 | 47.69 | 107 | 0.15 | 5.78 |

Each cold candidate trace captured the same three supplemental AWBs weighing 20,198 net lb. Across all six candidate traces, capture took 47.54–56.96 ms. Total first-request SQL statements rose from 40 on the human path and 42 on Otto to 107 on either candidate path. The writer-entry time was 0.14–0.20 ms and the total writer phase measured from BEGIN to the start of COMMIT was 4.07–6.40 ms. Subsequent loadsheets had a median of 38 → 37 statements for the pilot and 40 → 40 for Otto. Candidate repeat checks in Otto took 1.45–4.77 ms at the median, with a zero median capture call on the human path.

## Sequential loadsheet diagnosis

An interleaved profile used the explicit four-AWB loadsheet at 100,000 active AWBs in three isolated processes. It warmed up each process, then rotated upstream, candidate off and candidate on in six blocks of 20 requests per process. Only one process handled timed requests at a time. Each returned the same four shipment IDs. The profile measured wall time, calling-thread CPU, garbage collection, the existing selection and packing phases, and separate query traces.

| Scenario | Median wall | p95 wall | p99 wall | p95 thread CPU | p95 packing and release preparation | SQL statements in a traced request |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Upstream | 165 ms | 359 ms | 493 ms | 359 ms | 79 ms | 38 |
| Candidate off | 165 ms | 273 ms | 351 ms | 271 ms | 54 ms | 38 |
| Candidate on | 156 ms | 221 ms | 269 ms | 218 ms | 47 ms | 38 |

The isolated profile reversed the sequential tail ordering seen in the operational benchmark. The traces had identical statement counts, zero writer transactions and zero supplemental capture calls. Those manual loadsheets exclude capture by design. Their observed tails are CPU dominated and span existing loadsheet work. The measurements do not establish a candidate-specific cause for the sequential latency difference in the operational benchmark.

A second interleaved profile restored the same sequential Otto loadsheet, pilot booking and cancellation after each measured human request. Median human wall time was 173 ms upstream, 168 ms with the candidate off and 165 ms with it on. The corresponding p95 values were 267, 300 and 319 ms, and p99 values were 460, 351 and 385 ms. The 38-statement traces again used zero writer transactions and zero capture calls. The candidate p95 gap persisted with the surrounding requests and was smaller than in the operational passes. Its median and p99 were lower than upstream. The capture flag explains neither the shared SQLite writer failures nor the full sequential tail difference. The evidence leaves the sequential stress tail as a target-host staging check. No production performance change was made during final validation.

[Machine-readable benchmark and profile evidence](final-performance.json.gz) · [Final gates and owner staging](final-validation.md#acceptance-and-readiness)
