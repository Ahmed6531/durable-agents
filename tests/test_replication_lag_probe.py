"""T26 probe logic against fake regional clients (no AWS)."""
import io
import unittest

from scripts.replication_lag_probe import run, summarize


class FakeReplication:
    """Two clients over one store; B sees a write only after `delay_reads` reads."""

    def __init__(self, delay_reads):
        self.a_items, self.b_items, self.pending = {}, {}, []
        self.delay_reads = delay_reads
        self.a, self.b = _Client(self, "A"), _Client(self, "B")

    def tick(self):
        still = []
        for left, key, item in self.pending:
            if left <= 1:
                if item is None:
                    self.b_items.pop(key, None)
                else:
                    self.b_items[key] = dict(item)
            else:
                still.append((left - 1, key, item))
        self.pending = still

    def write(self, key, item):
        if item is None:
            self.a_items.pop(key, None)
        else:
            self.a_items[key] = dict(item)
        self.pending.append((self.delay_reads, key, item))


class _Client:
    def __init__(self, world, region):
        self.world, self.region = world, region

    @staticmethod
    def _k(Key):
        return (Key["PK"]["S"], Key["SK"]["S"])

    def put_item(self, TableName, Item):
        assert self.region == "A" and "status" not in Item  # never enters status-index
        self.world.write((Item["PK"]["S"], Item["SK"]["S"]), Item)

    def update_item(self, TableName, Key, UpdateExpression, ExpressionAttributeValues):
        item = dict(self.world.a_items[self._k(Key)], seq=ExpressionAttributeValues[":two"])
        self.world.write(self._k(Key), item)

    def delete_item(self, TableName, Key):
        self.world.write(self._k(Key), None)

    def get_item(self, TableName, Key, ConsistentRead):
        assert self.region == "B"
        self.world.tick()
        item = self.world.b_items.get(self._k(Key))
        return {"Item": item} if item else {}


class ProbeTests(unittest.TestCase):
    def test_measures_insert_and_update_and_cleans_up(self):
        world = FakeReplication(delay_reads=3)
        summary = run(world.a, world.b, "t", runs=4, pause_s=0, poll_s=0, timeout_s=5,
                      out=io.StringIO())
        self.assertEqual(summary["runs"], 4)
        self.assertEqual((summary["insert"]["n"], summary["update"]["n"]), (4, 4))
        self.assertEqual(world.a_items, {}, "every marker deleted in A")

    def test_timeout_is_counted_not_dropped(self):
        world = FakeReplication(delay_reads=10**9)
        summary = run(world.a, world.b, "t", runs=2, pause_s=0, poll_s=0, timeout_s=0.01,
                      out=io.StringIO())
        self.assertEqual(summary["insert"], {"n": 0, "timeouts": 2})
        self.assertEqual(world.a_items, {})

    def test_summary(self):
        s = summarize([10.0, 20.0, None, 30.0, 400.0])
        self.assertEqual((s["n"], s["timeouts"], s["median_ms"], s["max_ms"]), (4, 1, 25.0, 400.0))


if __name__ == "__main__":
    unittest.main()
