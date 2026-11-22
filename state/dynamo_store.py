"""DynamoDB StateStore (single table, see docs/contracts.md section "State").

Conditional writes are atomic only inside the region that receives them; Global Tables
replicate asynchronously (last writer wins). Cross-region safety relies on the lease
takeover margin, not on these conditions.
"""
from __future__ import annotations

import json
import os
from typing import Any, Optional

import boto3
from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
from botocore.exceptions import ClientError

from .store import (RUNNING, STATUSES, AlreadyExists, Checkpoint, Lease, LeaseHeld,
                    StateStore, Task, TaskNotFound, VersionConflict)

_ser, _de = TypeSerializer(), TypeDeserializer()


def _enc(d: dict) -> dict:
    return {k: _ser.serialize(v) for k, v in d.items() if v is not None}


def _dec(item: dict) -> dict:
    return {k: _de.deserialize(v) for k, v in item.items()}


def _cond_failed(e: ClientError) -> bool:
    return e.response["Error"]["Code"] in ("ConditionalCheckFailedException",
                                           "TransactionCanceledException")


def task_key(task_id: str) -> dict:
    return {"PK": f"TASK#{task_id}", "SK": "META"}


def checkpoint_key(task_id: str) -> dict:
    return {"PK": f"TASK#{task_id}", "SK": "CHECKPOINT"}


def intent_key(task_id: str, it: int) -> dict:
    return {"PK": f"TASK#{task_id}", "SK": f"INTENT#{it:06d}"}


def effect_key(task_id: str, it: int) -> dict:
    return {"PK": f"TASK#{task_id}", "SK": f"EFFECT#{it:06d}"}


def outbox_key(key: str) -> dict:
    return {"PK": f"OUTBOX#{key}", "SK": "OUTBOX"}


class DynamoStore(StateStore):
    def __init__(self, table_name: Optional[str] = None, region: Optional[str] = None,
                 endpoint_url: Optional[str] = None, client=None, **kw):
        super().__init__(**kw)
        self.table = table_name or os.environ.get("STATE_TABLE", "agent_state")
        self.db = client or boto3.client(
            "dynamodb",
            region_name=region or os.environ.get("AWS_REGION", "us-east-1"),
            endpoint_url=endpoint_url or os.environ.get("DYNAMODB_ENDPOINT"),
        )

    # ---------- low-level helpers ----------
    def _get(self, key: dict) -> Optional[dict]:
        r = self.db.get_item(TableName=self.table, Key=_enc(key), ConsistentRead=True)
        return _dec(r["Item"]) if "Item" in r else None

    def _put_once(self, key: dict, attrs: dict) -> None:
        try:
            self.db.put_item(TableName=self.table, Item=_enc({**key, **attrs}),
                             ConditionExpression="attribute_not_exists(PK)")
        except ClientError as e:
            if _cond_failed(e):
                raise AlreadyExists(f"{key['PK']}/{key['SK']}") from None
            raise

    def _update(self, key: dict, update: str, cond: str, values: dict,
                names: Optional[dict] = None) -> dict:
        args: dict[str, Any] = dict(TableName=self.table, Key=_enc(key), UpdateExpression=update,
                                    ConditionExpression=cond, ExpressionAttributeValues=_enc(values),
                                    ReturnValues="ALL_NEW")
        if names:
            args["ExpressionAttributeNames"] = names
        return _dec(self.db.update_item(**args)["Attributes"])

    def _scan(self, **kw) -> list[dict]:
        out, start = [], None
        while True:
            if start:
                kw["ExclusiveStartKey"] = start
            r = self.db.scan(TableName=self.table, ConsistentRead=True, **kw)
            out += [_dec(i) for i in r.get("Items", [])]
            start = r.get("LastEvaluatedKey")
            if not start:
                return out

    @staticmethod
    def _to_task(i: dict) -> Task:
        num = lambda k, d=0: int(i[k]) if k in i else d  # noqa: E731
        return Task(task_id=i["taskId"], ticket_text=i.get("ticketText", ""), status=i["status"],
                    owner_region=i.get("ownerRegion"), iteration=num("iteration"),
                    version=num("version"), lease_owner=i.get("leaseOwner"),
                    lease_expires_at=num("leaseExpiresAt", None), lease_epoch=num("leaseEpoch"),
                    created_at=num("createdAt"), updated_at=num("updatedAt"))

    # ---------- tasks ----------
    def create_task(self, task_id, ticket_text):
        now = self.clock()
        self._put_once(task_key(task_id), {
            "type": "task", "taskId": task_id, "ticketText": ticket_text, "status": "NEW",
            "iteration": 0, "version": 0, "leaseEpoch": 0, "createdAt": now, "updatedAt": now})
        return Task(task_id, ticket_text, created_at=now, updated_at=now)

    def get_task(self, task_id):
        i = self._get(task_key(task_id))
        return self._to_task(i) if i else None

    def _conflict_or_missing(self, task_id: str, expected: int):
        if self._get(task_key(task_id)) is None:
            return TaskNotFound(task_id)
        return VersionConflict(f"{task_id}: expected version {expected}")

    def set_status(self, task_id, status, expected_version):
        if status not in STATUSES:
            raise ValueError(status)
        try:
            a = self._update(task_key(task_id),
                             "SET #s = :s, version = version + :one, updatedAt = :now",
                             "attribute_exists(PK) AND version = :exp",
                             {":s": status, ":one": 1, ":now": self.clock(), ":exp": expected_version},
                             {"#s": "status"})
            return int(a["version"])
        except ClientError as e:
            if _cond_failed(e):
                raise self._conflict_or_missing(task_id, expected_version) from None
            raise

    # ---------- checkpoints ----------
    def save_checkpoint(self, checkpoint, expected_version):
        tid, new_v, now = checkpoint.task_id, expected_version + 1, self.clock()
        try:
            self.db.transact_write_items(TransactItems=[
                {"Update": {
                    "TableName": self.table, "Key": _enc(task_key(tid)),
                    "UpdateExpression": "SET version = :new, iteration = :it, updatedAt = :now",
                    "ConditionExpression": "attribute_exists(PK) AND version = :exp",
                    "ExpressionAttributeValues": _enc({":new": new_v, ":it": checkpoint.iteration,
                                                       ":now": now, ":exp": expected_version})}},
                {"Put": {
                    "TableName": self.table,
                    "Item": _enc({**checkpoint_key(tid), "type": "checkpoint", "taskId": tid,
                                  "iteration": checkpoint.iteration, "version": new_v,
                                  "history": json.dumps(checkpoint.history),
                                  "lastResult": json.dumps(checkpoint.last_result),
                                  "updatedAt": now})}},
            ])
            return new_v
        except ClientError as e:
            if _cond_failed(e):
                raise self._conflict_or_missing(tid, expected_version) from None
            raise

    def get_checkpoint(self, task_id):
        i = self._get(checkpoint_key(task_id))
        if not i:
            return None
        return Checkpoint(task_id, int(i["iteration"]), json.loads(i["history"]),
                          json.loads(i["lastResult"]), int(i["version"]))

    # ---------- intent / effect ----------
    def record_intent(self, task_id, iteration, data):
        self._put_once(intent_key(task_id, iteration),
                       {"type": "intent", "taskId": task_id, "iteration": iteration,
                        "data": json.dumps(data), "createdAt": self.clock()})

    def get_intent(self, task_id, iteration):
        i = self._get(intent_key(task_id, iteration))
        return json.loads(i["data"]) if i else None

    def record_effect(self, task_id, iteration, data):
        self._put_once(effect_key(task_id, iteration),
                       {"type": "effect", "taskId": task_id, "iteration": iteration,
                        "data": json.dumps(data), "createdAt": self.clock()})

    def get_effect(self, task_id, iteration):
        i = self._get(effect_key(task_id, iteration))
        return json.loads(i["data"]) if i else None

    # ---------- leases ----------
    def claim_lease(self, task_id, owner, region):
        t = self.get_task(task_id)
        if t is None:
            raise TaskNotFound(task_id)
        now = self.clock()
        if not self._takeover_allowed(t, owner, now):
            raise LeaseHeld(f"{task_id} held by {t.lease_owner} until {t.lease_expires_at}")
        epoch = t.lease_epoch + (1 if t.lease_owner not in (None, owner) else 0)
        values = {":me": owner, ":r": region, ":exp": now + self.lease_ms, ":ep": epoch, ":now": now}
        # Optimistic: the lease must still look exactly as we read it.
        if t.lease_owner is None:
            cond = "attribute_exists(PK) AND attribute_not_exists(leaseOwner)"
        else:
            cond = "leaseOwner = :seenOwner AND leaseExpiresAt = :seenExp"
            values |= {":seenOwner": t.lease_owner, ":seenExp": t.lease_expires_at}
        try:
            self._update(task_key(task_id),
                         "SET leaseOwner = :me, ownerRegion = :r, leaseExpiresAt = :exp, "
                         "leaseEpoch = :ep, updatedAt = :now", cond, values)
        except ClientError as e:
            if _cond_failed(e):
                raise LeaseHeld(f"{task_id}: lease changed while claiming") from None
            raise
        return Lease(task_id, owner, region, now + self.lease_ms, epoch)

    def renew_lease(self, task_id, owner):
        now = self.clock()
        try:
            a = self._update(task_key(task_id), "SET leaseExpiresAt = :exp, updatedAt = :now",
                             "leaseOwner = :me", {":me": owner, ":exp": now + self.lease_ms, ":now": now})
        except ClientError as e:
            if _cond_failed(e):
                raise LeaseHeld(f"{task_id}: not owned by {owner}") from None
            raise
        return Lease(task_id, owner, a.get("ownerRegion", ""), now + self.lease_ms,
                     int(a.get("leaseEpoch", 0)))

    def release_lease(self, task_id, owner):
        try:
            self._update(task_key(task_id), "REMOVE leaseOwner, leaseExpiresAt SET updatedAt = :now",
                         "leaseOwner = :me", {":me": owner, ":now": self.clock()})
        except ClientError as e:
            if _cond_failed(e):
                raise LeaseHeld(f"{task_id}: not owned by {owner}") from None
            raise

    # ---------- recovery ----------
    def find_recoverable(self):
        # Scan is fine at experiment scale (tens of tasks); a status GSI can replace it later.
        items = self._scan(FilterExpression="SK = :meta AND #s = :run",
                           ExpressionAttributeNames={"#s": "status"},
                           ExpressionAttributeValues=_enc({":meta": "META", ":run": RUNNING}))
        now = self.clock()
        return [t for t in map(self._to_task, items) if self._takeover_allowed(t, "\0recovery", now)]

    # ---------- outbox ----------
    def put_outbox(self, idempotency_key, record):
        self._put_once(outbox_key(idempotency_key),
                       {"type": "outbox", "idempotencyKey": idempotency_key,
                        "data": json.dumps(record), "createdAt": self.clock()})

    def get_outbox(self, idempotency_key):
        i = self._get(outbox_key(idempotency_key))
        return json.loads(i["data"]) if i else None

    def list_outbox(self):
        items = self._scan(FilterExpression="begins_with(PK, :p)",
                           ExpressionAttributeValues=_enc({":p": "OUTBOX#"}))
        return [dict(json.loads(i["data"]), idempotencyKey=i["idempotencyKey"]) for i in items]


def create_local_table(client, table_name: str = "agent_state") -> None:
    """Create the table on DynamoDB Local (tests / dev only; real tables come from Terraform)."""
    client.create_table(TableName=table_name, BillingMode="PAY_PER_REQUEST",
                        AttributeDefinitions=[{"AttributeName": "PK", "AttributeType": "S"},
                                              {"AttributeName": "SK", "AttributeType": "S"}],
                        KeySchema=[{"AttributeName": "PK", "KeyType": "HASH"},
                                   {"AttributeName": "SK", "KeyType": "RANGE"}])
