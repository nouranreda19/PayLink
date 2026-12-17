# PayLink NFR-2 Load Test Report

## 1. Test Overview

- **Tool:** Locust 2.48.0
- **Test date:** December 17, 2026
- **Duration:** 60 seconds
- **Concurrent users:** 40
- **Target:** 100 requests per second
- **Tested endpoints:** ElectroCo, AquaCo, and TopUpNet mock billers
- **Test type:** Direct mock-biller endpoint load test

## 2. Overall Results

| Metric | Result |
|---|---:|
| Total requests | 9,999 |
| Average throughput | 193.93 requests/second |
| Average response time | 67 ms |
| Median response time | 58 ms |
| 95th percentile | 120 ms |
| 99th percentile | 320 ms |
| Failed requests | 0 |
| Failure rate | 0% |

## 3. Per-Biller Results

| Mock Biller | Requests | Throughput | Failures |
|---|---:|---:|---:|
| AquaCo | 3,392 | 65.79 req/s | 0 |
| ElectroCo | 3,285 | 63.71 req/s | 0 |
| TopUpNet | 3,322 | 64.43 req/s | 0 |
| **Total** | **9,999** | **193.93 req/s** | **0** |

## 4. Conclusion

The direct mock-biller load test exceeded the NFR-2 target of 100 requests per second over a 60-second test duration.

The test processed 9,999 requests with an average throughput of 193.93 requests per second and zero reported failures.

The average response time was 67 ms, while the 95th percentile response time was 120 ms.

## 5. Scope and Limitations

This test sent requests directly to the ElectroCo, AquaCo, and TopUpNet mock-biller endpoints.

It did not measure end-to-end PayLink payment workflow throughput, including wallet processing, database transactions, message publishing, and asynchronous callback completion.

TopUpNet results represent accepted requests, not completed asynchronous callbacks.

Therefore, the results demonstrate the throughput of the tested mock-biller endpoints and should not be interpreted as the overall PayLink system throughput.

## 6. Evidence

The following files provide the test configuration and recorded results:

- `locustfile.py`
- `reports/nfr2-40users.txt`
- `reports/nfr2-summary.md`
