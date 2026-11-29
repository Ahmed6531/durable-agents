"""scripts/cost_report.py: unit rates, cost per setup per hour and per task, offline."""
import unittest

from scripts.cost_report import per_task, summarize


def row(usage, cost, qty, service="svc", day="2026-11-24"):
    return {"day": day, "service": service, "usageType": usage, "cost": cost, "quantity": qty,
            "unit": "Hrs", "estimated": True}


ROWS = [
    row("LoadBalancerUsage", 2.25, 100, "Amazon Elastic Load Balancing"),
    row("USW2-LoadBalancerUsage", 2.25, 100, "Amazon Elastic Load Balancing"),
    row("LCUUsage", 0.10, 12.5, "Amazon Elastic Load Balancing"),
    row("BoxUsage:t3.small", 2.08, 100, "Amazon Elastic Compute Cloud - Compute"),
    row("USE1-PublicIPv4:InUseAddress", 1.0, 200, "Amazon Virtual Private Cloud"),
    row("EBS:VolumeUsage.gp3", 0.08, 1.0, "EC2 - Other"),
    row("USW2-BoxUsage:t3.micro", 0.10, 10, "Amazon Elastic Compute Cloud - Compute", "2026-11-22"),
]


class CostReportTests(unittest.TestCase):
    def setUp(self):
        self.s = summarize(ROWS, {"USW2-BoxUsage:t3.micro"})

    def test_excluded_usage_types_are_left_out_of_the_total(self):
        self.assertEqual(self.s["excluded"]["cost"], 0.1)
        self.assertAlmostEqual(self.s["total"], 2.25 + 2.25 + 0.10 + 2.08 + 1.0 + 0.08, places=2)

    def test_unit_rates_are_cost_over_quantity(self):
        self.assertAlmostEqual(self.s["unitRates"]["albHour"]["rate"], 0.0225)
        self.assertAlmostEqual(self.s["unitRates"]["t3smallHour"]["rate"], 0.0208)
        self.assertAlmostEqual(self.s["unitRates"]["publicIpv4Hour"]["rate"], 0.005)
        self.assertAlmostEqual(self.s["unitRates"]["lcuPerAlbHour"], 0.0005)

    def test_setup_c_costs_one_instance_more_than_a_and_b(self):
        p = self.s["perSetup"]
        # each figure is rounded to 4 decimals separately
        self.assertAlmostEqual(p["C"]["usdPerHour"] - p["B"]["usdPerHour"], self.s["perInstanceUsdPerHour"], delta=0.0002)
        self.assertEqual(p["A"]["usdPerHour"], p["B"]["usdPerHour"])
        self.assertAlmostEqual(p["night"]["usdPerHour"], self.s["alwaysOnUsdPerHour"], places=4)
        # always on: 2 ALBs (0.0225 + 0.0005 LCU) + 4 IPs (0.005)
        self.assertAlmostEqual(self.s["alwaysOnUsdPerHour"], 2 * 0.023 + 4 * 0.005, places=4)

    def test_cost_per_task_uses_duration_tasks_and_cold_b_minutes(self):
        runs = [{"runId": "r", "setup": "C", "start": "2026-11-26T20:00:00Z", "end": "2026-11-26T20:30:00Z", "tasks": 5},
                {"runId": "b", "setup": "B", "start": "2026-11-26T20:00:00Z", "end": "2026-11-26T20:30:00Z", "tasks": 5,
                 "bUpMinutes": 30}]
        c, b = per_task(runs, self.s)
        self.assertAlmostEqual(c["runUsd"], self.s["perSetup"]["C"]["usdPerHour"] / 2, places=3)
        self.assertAlmostEqual(c["perTaskUsd"], c["runUsd"] / 5, places=4)
        self.assertAlmostEqual(b["runUsd"], c["runUsd"], places=3)  # B with B up all run = C


if __name__ == "__main__":
    unittest.main()
