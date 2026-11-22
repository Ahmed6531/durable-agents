"""Delete one run's task and outbox rows from agent_state, so a dataset can be run again
(task ids are write-once). Lists only, unless --yes. Deletes in one region replicate to the other.

    python -m scripts.clear_tasks --prefix t28          # show what would be deleted
    python -m scripts.clear_tasks --prefix t28 --yes    # delete, then check both regions
"""
import argparse
import re
import sys
import time

PREFIX_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{2,}$")  # at least 3 chars: never "" or "t"


def matching(client, table, prefix):
    """Keys (PK, SK) of items whose PK is TASK#<prefix>... or OUTBOX#<prefix>..."""
    kw = {"TableName": table, "ConsistentRead": True, "ProjectionExpression": "PK, SK",
          "FilterExpression": "begins_with(PK, :t) OR begins_with(PK, :o)",
          "ExpressionAttributeValues": {":t": {"S": f"TASK#{prefix}"}, ":o": {"S": f"OUTBOX#{prefix}"}}}
    keys = []
    while True:
        r = client.scan(**kw)
        keys += [{"PK": i["PK"], "SK": i["SK"]} for i in r["Items"]]
        if "LastEvaluatedKey" not in r:
            return keys
        kw["ExclusiveStartKey"] = r["LastEvaluatedKey"]


def clear(client, table, prefix, yes):
    if not PREFIX_RE.match(prefix):
        raise ValueError("prefix must be 3+ letters, digits, '-' or '_'")
    keys = matching(client, table, prefix)
    for k in sorted(keys, key=lambda k: (k["PK"]["S"], k["SK"]["S"])):
        print(("deleting " if yes else "would delete ") + f"{k['PK']['S']} {k['SK']['S']}")
        if yes:
            client.delete_item(TableName=table, Key=k)
    return len(keys)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--prefix", required=True, help="task id prefix of the run, e.g. t28")
    p.add_argument("--table", default="agent_state")
    p.add_argument("--region", default="us-east-1")
    p.add_argument("--yes", action="store_true", help="really delete")
    a = p.parse_args(argv)
    import boto3
    n = clear(boto3.client("dynamodb", region_name=a.region), a.table, a.prefix, a.yes)
    print(f"{n} items {'deleted' if a.yes else 'matched (dry run, add --yes to delete)'}")
    if a.yes:
        time.sleep(5)  # let the deletes replicate before checking
        for region in ("us-east-1", "us-west-2"):
            left = len(matching(boto3.client("dynamodb", region_name=region), a.table, a.prefix))
            print(f"{region}: {left} left")
    return 0


if __name__ == "__main__":
    sys.exit(main())
