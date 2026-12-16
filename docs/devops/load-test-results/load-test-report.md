

\# PayLink Load Test Report



\## Test Overview

\- Tool: Locust 2.48.0

\- Duration: 60 seconds

\- Virtual users: 40

\- Target: 100 requests per second

\- Tested services: ElectroCo and AquaCo mock billers

\- Test date: December 16, 2026



\## Results



| Metric | Result |

|---|---:|

| Total requests | 5,479 |

| Average throughput | 96.30 requests/second |

| Peak observed interval | 108.60 requests/second |

| Failed requests | 0 (0%) |

| Average response time | 327 ms |

| 95th percentile | 500 ms |



\## Conclusion



Both mock biller endpoints completed the test with zero reported failures, meeting the error-rate requirement.



The test reached more than 100 requests per second during several intervals, but the overall average was 96.30 requests per second, below the target of 100 requests per second.



CPU utilization exceeded 90% during the test, which may have limited the load generator's throughput.



A further test using a dedicated or distributed load generator is recommended.



\## Scope and Limitations



This test sent requests directly to the ElectroCo and AquaCo mock biller endpoints. It did not test the complete PayLink payment workflow.



\## Evidence



The accompanying HTML and CSV files contain the Locust test results and statistics.
