# Performance measurements

Use the same reference revision, checkout dependencies, CPU affinity and fixture parameters for both runs. Measurements are local Flask HTTP handler calls, including authentication and response serialization, without transport, browser or proxy overhead. First request means the first call to that path after startup and seeding. Cache hits and misses are distinguished separately in the Network Dashboard replay.

```sh
taskset -c 0 python tools/benchmark_pac_opt.py growth /path/to/growth-before.json \
  --checkout /path/to/upstream-checkout --seconds 120
taskset -c 0 python tools/benchmark_pac_opt.py growth /path/to/growth-after.json --seconds 120
```

The harness generates only synthetic data, prevents application network connections, and uses temporary copies. It records HTTP status, latency distributions, bytes, isolated SQL traces, plans, process I/O/RSS, worker timings and backup verification. Run `normal` and `stress` with the same arguments for both versions. See [storage and preservation](database-retention.md) for fixture assumptions.
