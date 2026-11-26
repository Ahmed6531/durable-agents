# Cost sheet v1 (#45)

As of Nov 23, 2026. **The project has used $1.12 of AWS so far (Nov 20–23), all covered by credits.** Running costs about $2.86 a day in setups A and B, and $3.50 in setup C, with 2 instances in region A since Nov 24 (it was $2.20 and $2.84 with one).

Measured numbers come from Cost Explorer (gross usage, before credits). Cost Explorer lags up to a day, so Nov 23 is partial. Hourly rates are AWS list prices for us-east-1; us-west-2 is the same for these services.

## Measured spend, project period

| Service | USD |
| --- | ---: |
| Elastic Load Balancing | 0.46 |
| EC2 compute | 0.28 |
| VPC (public IPv4 addresses) | 0.25 |
| EC2 other (EBS volumes) | 0.09 |
| Cost Explorer API | 0.03 |
| Bedrock | 0.02 |
| **Total** | **1.12** |

By day: Nov 20 $0.03, Nov 21 $0.02, Nov 22 $0.75 (ALBs and instances start), Nov 23 $0.32 (partial).

- DynamoDB, SQS, Lambda, S3, SSM and CloudWatch Logs are still inside free allowances (no line above $0.005).
- The domain `durable-agents.click` ($3.00, one-off) does not show in Cost Explorer yet.
- The account's November total is $8.96 because it includes usage from before Nov 20 that is not part of this project (ECS, EKS and EC2). The `durable-agents-spend` budget alerts at $20, $50 and $80 count that too.

## Running cost per setup

| Part | USD per hour | Notes |
| --- | ---: | --- |
| 2 ALBs + their 4 public IPs | 0.065 | $0.0225/h per ALB, $0.005/h per IP. Always on while the stack exists. |
| Region A instance, ×2 since Nov 24 (t3.small + public IP + 8 GB disk) | 0.027 each | $0.0208 + $0.005 + about $0.001 |
| Region B instance (warm standby, setup C only) | 0.027 | same |

| Setup | Instances running | USD per hour | USD per day |
| --- | --- | ---: | ---: |
| A (no checkpoint) or B (cold standby) | 2 in A | 0.119 | 2.86 |
| C (warm standby) | 2 in A, 1 in B | 0.146 | 3.50 |
| Night (`teardown.sh night`) | none | 0.065 | 1.56 |

Scale-out can add instances during a burst, up to 4 per region at $0.027/h each. It never scales in by itself; `reset_state.sh` or `teardown.sh` brings the count back down. Per-request services (DynamoDB, SQS, Lambda, Bedrock on the stub) add cents per run, not per hour. Route 53 adds $0.50 a month for the hosted zone. The two health checks are AWS endpoints, $0.50 a month each at most.

## Against the forecast

The forecast (`aws-cost-forecast.md`, Nov 20) expected $10.60 by Day 4 including a $5 domain. Actual is $1.12 plus the $3 domain, because the ALBs started on Day 3 instead of Day 2 and instances were off most of the time. The $20 alert is not expected before Day 8 at this rate.

## Sources
- [Elastic Load Balancing pricing](https://aws.amazon.com/elasticloadbalancing/pricing/), [VPC public IPv4 pricing](https://aws.amazon.com/vpc/pricing/), [EC2 T3](https://aws.amazon.com/ec2/instance-types/t3/), [Route 53 pricing](https://aws.amazon.com/route53/pricing/)
- Cost Explorer `get-cost-and-usage`, record type Usage, Nov 20–23, read Nov 23.
