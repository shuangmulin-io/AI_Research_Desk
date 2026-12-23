# Nimbus Storage v2.4 Product Specification

## Pricing and Refund Terms

Standard Hot Storage is priced at $0.022 per GB-month with zero intra-region egress fees. Enterprise customers who commit to an annual contract receive a 20% annual enterprise discount applied automatically at invoice generation. New paid accounts are eligible for a 30-day full refund from the initial subscription activation date if total usage stays below 5 TB.

## Storage Tiers and Availability

Nimbus Storage v2.4 offers three storage tiers: Hot Storage (sub-20 ms median GET latency), Infrequent Access (30-day minimum storage duration), and Cold Archive (6-hour standard retrieval window). Production availability SLA for Nimbus Storage v2.4 is 99.95% monthly uptime, backed by SHA-256 checksums across three availability zones.

## Regions and Encryption

Regional data residency guarantees are available in US-East, EU-Frankfurt, and AP-Singapore. All stored objects use AES-256 encryption at rest and TLS 1.3 encryption in transit.
