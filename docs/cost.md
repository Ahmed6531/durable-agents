# Cost sheet v2 (#45)

As of Nov 26, 2026. **The project has used $8.26 of AWS (Nov 20–26) plus the $3.00 domain.** Credits cover the AWS usage; the domain is the only real charge ($3.00 net after credits). Running costs, measured: **$0.119 an hour in setups A and B, $0.146 in setup C, $0.066 at night.**

All numbers come from Cost Explorer (`get-cost-and-usage`, record type Usage, gross before credits), read Nov 26. Cost Explorer lags up to a day, so Nov 26 is partial. The `project` tag is not activated for cost allocation, so project spend is separated by usage type: two lines that are not this project are left out (below).

## Measured spend, project period

| Service | USD |
| --- | ---: |
| Elastic Load Balancing | 4.10 |
| VPC (public IPv4 addresses) | 1.75 |
| EC2 compute (t3.small) | 1.54 |
| Route 53 (hosted zone + health checks) | 0.70 |
| EC2 other (EBS volumes) | 0.08 |
| Cost Explorer API | 0.07 |
| Bedrock | 0.02 |
| DynamoDB | 0.02 |
| **Total** | **8.26** |

By day: Nov 20 $0.01, Nov 21 $0.00, Nov 22 $0.62 (ALBs and instances start), Nov 23 $2.67 (includes the $0.50 hosted zone month), Nov 24 $2.23, Nov 25 $2.05 (teardown at night), Nov 26 $0.68 (partial).

- Left out, not this project: a t3.micro in us-west-2 that ran 10 h on Nov 22 ($0.10) and an EBS volume in eu-west-2 that existed until Nov 22 ($0.07). Neither exists any more.
- SQS, Lambda, S3, SSM and CloudWatch Logs are inside free allowances (no line above $0.005).
- The domain `durable-agents.click` ($3.00, one-off) is billed outside Cost Explorer's usage lines, but the budget counts it.

## Measured unit rates

Cost divided by billed quantity, Nov 20–26:

| Item | Billed quantity | USD | Rate |
| --- | ---: | ---: | --- |
| ALB hours (both regions) | 178 h | 4.01 | $0.0225 per ALB-hour |
| ALB capacity units (LCU) | 11.3 LCU-h | 0.09 | about $0.0005 per ALB-hour at our load |
| t3.small instance hours | 73.8 h | 1.54 | $0.0208 per hour |
| Public IPv4 addresses | 349 h | 1.75 | $0.005 per address-hour |
| EBS gp3 | 0.94 GB-month | 0.08 | $0.08 per GB-month, so $0.0009 per hour for an 8 GB disk |
| Route 53 | 1 zone, 2 health checks | 0.70 | $0.50 a month for the zone, $1.00 per check-month so far |

## Running cost per setup

Built from the measured rates. Each ALB has 2 public IPs (one per subnet); each instance has 1 public IP and an 8 GB disk.

| Part | USD per hour |
| --- | ---: |
| Always on: 2 ALBs (0.023 each with LCU) + their 4 public IPs (0.005 each) | 0.066 |
| Per instance: t3.small 0.0208 + public IP 0.005 + disk 0.0009 | 0.027 |

| Setup | Instances running | USD per hour | USD per day |
| --- | --- | ---: | ---: |
| A (no checkpoint) or B (cold standby) | 2 in A | 0.119 | 2.87 |
| C (warm standby) | 2 in A, 1 in B | 0.146 | 3.51 |
| Night (`teardown.sh night`) | none | 0.066 | 1.58 |

Check against the bill: Nov 24 ran region A with 1 instance all day, which these rates put at $0.093 × 24 = $2.22. Cost Explorer shows $2.23 for that day.

Scale-out can add instances during a burst, up to 4 per region at $0.027/h each. It never scales in by itself; `reset_state.sh` or `teardown.sh` brings the count back down. Per-request services (DynamoDB, SQS, Lambda, Bedrock on the stub) add cents per run, not per hour. A failover in setup B adds B's instance for as long as it runs (about $0.003 for a 5-minute failure).

## Budget

- The `durable-agents-spend` budget counts the whole account, including usage from before Nov 20 that is not this project (ECS, EKS, EC2: about $8 in November) and the domain. On Nov 26 it showed **$19.27 actual, $22.98 forecast** for November.
- **The $20 alert is expected today (Nov 26)**, at about $3 a day. Nothing is wrong: it is the threshold, not a problem. The next alerts are $50 and $80, which this rate does not reach in November.

## Against the forecast

The forecast (`aws-cost-forecast.md`, Nov 20) expected about $10.60 by Day 4 including a $5 domain. Actual by Day 4 was $1.12 plus the $3 domain, because the ALBs started on Day 3 and instances were off most of the time. Since Day 4 the project runs at the forecast's daily rate (about $2–3.50 a day depending on the setup).

## Sources
- Cost Explorer `get-cost-and-usage`, record type Usage, Nov 20–27 by service, usage type and day, read Nov 26. Budget figures from `aws budgets describe-budgets`, read Nov 26.
- List prices for comparison (they match the measured rates): [Elastic Load Balancing pricing](https://aws.amazon.com/elasticloadbalancing/pricing/), [VPC public IPv4 pricing](https://aws.amazon.com/vpc/pricing/), [EC2 T3](https://aws.amazon.com/ec2/instance-types/t3/), [Route 53 pricing](https://aws.amazon.com/route53/pricing/)
