
# NFR-2 Load Test Results

**Date:** 17 December 2026  
**Tool:** Locust 2.48.0  
**Duration:** 60 seconds  
**Concurrent users:** 40  
**Mock billers:** ElectroCo, AquaCo, TopUpNet

## Overall Results

| Metric | Result |
|---|---:|
| Total requests | 9,999 |
| Throughput | 193.93 req/s |
| Average response time | 67 ms |
| Median response time | 58 ms |
| 95th percentile | 120 ms |
| 99th percentile | 320 ms |
| Failed requests | 0 |
| Failure rate | 0% |

## Per-Biller Results

| Biller | Requests | Throughput | Failures |
|---|---:|---:|---:|
| AquaCo | 3,392 | 65.79 req/s | 0 |
| ElectroCo | 3,285 | 63.71 req/s | 0 |
| TopUpNet | 3,322 | 64.43 req/s | 0 |

## Conclusion

The direct mock-biller load test exceeded the NFR-2 target of 100 requests per second over 60 seconds.

All three mock billers were tested with zero reported failures.

Note: This is a direct mock-biller benchmark, not an end-to-end PayLink payment throughput test. TopUpNet results represent accepted requests, not completed callbacks.
