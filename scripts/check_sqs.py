"""Check the real SQS queue once Kamel has created it. Run on your laptop:

    python scripts/check_sqs.py --queue-url <url> --region us-east-1 --profile durable

It sends one message, receives it, waits past the visibility timeout to see it
come back (crash recovery), then deletes it and confirms it is gone.
"""

import argparse
import json
import time

import boto3


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--queue-url", required=True)
    p.add_argument("--region", default="us-east-1")
    p.add_argument("--profile", default=None)
    a = p.parse_args()

    sqs = boto3.Session(profile_name=a.profile, region_name=a.region).client("sqs")
    attrs = sqs.get_queue_attributes(QueueUrl=a.queue_url, AttributeNames=["All"])["Attributes"]
    vt = int(attrs["VisibilityTimeout"])
    print("visibility timeout:", vt, "s (contract: 60)")
    print("dead-letter policy:", attrs.get("RedrivePolicy", "MISSING (contract: DLQ after 5)"))

    body = {"taskId": "check-" + str(int(time.time())), "iteration": 0}
    sqs.send_message(QueueUrl=a.queue_url, MessageBody=json.dumps(body))
    print("1. sent", body)

    def receive():
        r = sqs.receive_message(QueueUrl=a.queue_url, WaitTimeSeconds=5, MaxNumberOfMessages=10)
        return [m for m in r.get("Messages", []) if json.loads(m["Body"]) == body]

    assert receive(), "FAILED: message not received"
    print("2. received (now hidden)")
    print(f"3. waiting {vt + 2} s, not deleting (simulated crash) ...")
    time.sleep(vt + 2)
    again = receive()
    assert again, "FAILED: message did not come back"
    print("4. came back after the timeout: OK")
    sqs.delete_message(QueueUrl=a.queue_url, ReceiptHandle=again[0]["ReceiptHandle"])
    print("5. deleted")
    time.sleep(vt + 2)
    assert not receive(), "FAILED: message came back after delete"
    print("6. gone for good: OK\nALL CHECKS PASSED")


if __name__ == "__main__":
    main()
