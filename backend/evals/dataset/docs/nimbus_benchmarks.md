# Internal Storage Benchmark Notes — September 2026

## Test Methodology

Internal load testing was conducted on September 18, 2026 using a 10 TB mixed analytical workload (60% reads, 40% writes) with an average object size of 4 MB. Both Nimbus Storage v2.4 and Borealis Vault were benchmarked in identical US-East clusters.

## Latency and Throughput Comparison

Nimbus Storage v2.4 achieved a median GET latency of 16 ms compared to Borealis Vault at 23 ms. At tail latency, Nimbus Storage v2.4 recorded a p99 GET latency of 58 ms versus 89 ms for Borealis Vault. Sustained write throughput reached 5.2 GB/s for Nimbus Storage v2.4 and 3.8 GB/s for Borealis Vault.

## Pricing, SLA, and Archive Trade-offs

Nimbus Storage v2.4 hot storage costs $0.022 per GB-month versus Borealis Vault at $0.026 per GB-month. Borealis Vault guarantees a 99.95% availability SLA, whereas Borealis Vault retains an advantage on archive speed by providing instant archive retrieval via warm-indexed archives compared to Nimbus Storage v2.4's 6-hour standard Cold Archive retrieval window.
