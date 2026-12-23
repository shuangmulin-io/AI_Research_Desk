# Nimbus Security and Operational Notes

## Compliance Certifications

Nimbus Storage v2.4 completed its SOC 2 Type II audit in April 2026 and holds active ISO/IEC 27001 certification. Security reviews are published annually to customers under NDA.

## Rate Limits and Operational Constraints

Standard API gateways enforce a default rate limit of 12,000 requests per second per project. Single-bucket sustained write bursts exceeding 6.5 GB/s trigger automatic throttling on standard accounts unless pre-provisioned by support.

## Beta Features and Regional Limitations

Cross-region active-active writes remain in private beta and are explicitly excluded from the production availability SLA. Customer-managed hardware security modules (HSM) are currently unavailable in AP-Singapore, with general availability targeted for Q2 2027.
