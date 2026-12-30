# Revised DC-06 verification

The starting revision is upstream main `35b7c43`. No owner snapshot or production controls were used. The public dataset estimates and all PAC workload observations below have different scopes.

## Empirical calibration checks

The directed metropolitan FAF calibration covers 152 catalogue lanes with reported records. The held-out gravity comparison used 1,187 training and 309 held-out directed metro cells. The no-distance PPML specification had weighted absolute percentage error of 116.58%, versus 116.75% with distance. Both estimated about 146,000 short tons on a holdout of 219,789 short tons. The reference therefore uses directly observed cells and retains the existing regional directional fallback when a comparable domestic cell is missing. No fitted distance term runs in production.

| T-100 domestic all-cargo fleet family | Jan–Sep departures | Jan–Sep freight / payload | Oct–Dec freight / payload |
| --- | ---: | ---: | ---: |
| Cessna/ATR/Saab and other selected feeders | 80,184 | 32.3% | 30.6% |
| Boeing 757 | 63,245 | 39.6% | 37.9% |
| Boeing 767 | 138,632 | 46.8% | 46.2% |
| MD-11 | 35,363 | 43.9% | 42.4% |
| Boeing 777 | 4,750 | 48.9% | 45.7% |
| Boeing 747 | 15,334 | 44.2% | 38.9% |
| A300/A310 | 54,904 | 45.9% | 44.4% |
| Boeing 737 | 31,976 | 33.2% | 31.9% |

These are ratios of aggregate freight weight to available payload. The underlying monthly route-carrier-aircraft row quantiles are retained in the [calibration evidence](calibration-evidence.json.gz). Published all-cargo B757/B767 figures support screening a 45% reference across the synthetic fleet. Feeder and 747 observations support testing a lower reference too. A 55% system rate would exceed many observed ratios. The reference is a spot marketing parameter, distinct from the achieved net utilization on each flight.

A same-mean count sensitivity used 40,000 trials per mean and distribution. At 12 expected requests, the Poisson draw had variance 12.15 and exceeded 18 requests in 3.83% of trials. A gamma-Poisson model with shape 2 had variance 82.81 and exceeded the same ceiling in 19.69%. Under observed demand censoring and no public AWB-count series, adopting the clustered distribution would add a poorly identified parameter and often defer more work. The benchmark records both models and keeps Poisson as the starting process. Shipment weights remain compound and variable.

## Staged and matched operating verification

Full-network inputs use the tracked timetable, mixed Basic and Advanced access, actual technical rotation logic and synthetic human and Otto intentions. The paired seeds are 231, 946 and 1619. Each full run has 14 warm-up days and 90 measured days, using the same exogenous timetable and cost inputs before and after the change. A decision to activate requires the complete measured comparison. The shorter stage comparison uses the representative roster and is intended for sensitivity, not inference about production performance.

The upstream A run uses the exact upstream worktree. B uses the candidate with `--research-only`. C adds departure-backed generation with `--departure-target 45 --road-radius 0`. The D scenarios use `--road-radius 300` and compare `--departure-target 35`, `45` and `55`. Radius zero disables the newly inferred departure road alternative. Existing upstream road consignment commitments remain valid in both treatments. The calibrated commodity and tariff controls are held on across all cells.

This draft uses the control labels in the requirement. The established replay runner's separate `--control D` means that the DC-04 commodity mix and tariff are held on for every experiment, including upstream scenario A. Example for the final candidate:

```sh
python tools/cargo_sustainability.py --control D --seed 231 \
  --roster catalogue --soc-rotations --warmup-days 14 --measured-days 90 \
  --departure-target 45 --road-radius 300 --scratch /path/to/scratch --output candidate-231.json
```

The full matched comparison is in progress. Earlier departure-generation evidence remains available in [the pre-revision evidence](replay.md) as a control for engineering and initial operations.

## Decision while verification is open

- **Technical merge — NO-GO while the revised test and replay report is open.**
- **Owner staging — CONDITIONAL GO for deployment with the feature disabled**, subject to applicable suite and startup checks. Active trial needs owner authorization, the completed paired comparison and accepted latency and financial findings.
- **Commercial production activation — NO-GO.** A successful cold loadsheet, correctly settled test duty or global benchmark does not establish network-wide benefit. The owner must also accept the conservative cost assumptions and operational margins.
