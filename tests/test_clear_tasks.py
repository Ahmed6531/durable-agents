"""clear_tasks deletes only the run's rows, only with yes=True, and refuses broad prefixes."""
import pytest

from scripts.clear_tasks import clear


class FakeDynamo:
    def __init__(self, pks):
        self.items = {(pk, "X"): True for pk in pks}
        self.deleted = []

    def scan(self, **kw):
        t, o = kw["ExpressionAttributeValues"][":t"]["S"], kw["ExpressionAttributeValues"][":o"]["S"]
        hits = [{"PK": {"S": pk}, "SK": {"S": sk}} for pk, sk in self.items if pk.startswith((t, o))]
        page = 0 if "ExclusiveStartKey" not in kw else kw["ExclusiveStartKey"]["page"]
        out = {"Items": hits[page * 2:(page + 1) * 2]}  # two per page, to exercise paging
        if (page + 1) * 2 < len(hits):
            out["LastEvaluatedKey"] = {"page": page + 1}
        return out

    def delete_item(self, TableName, Key):
        self.deleted.append(Key["PK"]["S"])
        del self.items[(Key["PK"]["S"], Key["SK"]["S"])]


PKS = ["TASK#t28s-01", "TASK#t28s-02", "OUTBOX#t28s-01#2#issue_refund", "TASK#v0-01", "OUTBOX#v0-01#2#issue_refund"]


def test_dry_run_deletes_nothing():
    db = FakeDynamo(PKS)
    assert clear(db, "agent_state", "t28", yes=False) == 3 and db.deleted == []


def test_deletes_only_matching_rows_across_pages():
    db = FakeDynamo(PKS)
    assert clear(db, "agent_state", "t28", yes=True) == 3
    assert sorted(pk for pk, _ in db.items) == ["OUTBOX#v0-01#2#issue_refund", "TASK#v0-01"]


@pytest.mark.parametrize("prefix", ["", "t", "t2", "t28*", "a b"])
def test_refuses_broad_or_odd_prefixes(prefix):
    with pytest.raises(ValueError):
        clear(FakeDynamo(PKS), "agent_state", prefix, yes=True)
