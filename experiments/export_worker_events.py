"""Run-scoped CloudWatch export. AWS reads require --aws; raw pages are retained."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import time

from experiments.metrics import normalize_event, read_json, timestamp
from scripts.audit_run import LOG_GROUPS, parse_event_line


def manifest(path):
    text = Path(path).read_text()
    try:
        value = read_json(text)
    except ValueError:
        starts = [e for e in map(read_json, text.splitlines()) if e.get('eventType') == 'run_started']
        if len(starts) != 1:
            raise ValueError('need exactly one original run_started manifest')
        value = dict(runId=starts[0]['runId'], taskIds=starts[0]['details']['taskIds'])
    ids = value.get('taskIds')
    if (not isinstance(value.get('runId'), str) or not value['runId'] or not isinstance(ids, list) or not ids
            or any(not isinstance(t, str) or not t.startswith(value['runId'] + '-') for t in ids)
            or len(set(ids)) != len(ids)):
        raise ValueError('need one runId and unique run-scoped accepted task IDs')
    return value['runId'], set(ids)


def export(path, output, start, end, pages):
    run, ids = manifest(path)
    left, right = timestamp(start), timestamp(end)
    if left >= right:
        raise ValueError('start must precede end (aware UTC timestamps)')
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    reports, issues = {}, []
    for letter, region in [('a', 'us-east-1'), ('b', 'us-west-2')]:
        records, seen = [], {}
        try:
            for i, page in enumerate(pages(region, int(left.timestamp()*1000), int(right.timestamp()*1000))):
                (output / f'raw-{letter}-{i:04d}.json').write_text(json.dumps(page, indent=2, default=str)+'\n')
                for row in page.get('events', []):
                    identity = row.get('eventId')
                    if not identity or not isinstance(row.get('message'), str):
                        raise ValueError('CloudWatch event needs eventId/message')
                    if identity in seen:
                        if seen[identity] != row:
                            raise ValueError('conflicting CloudWatch eventId')
                        continue
                    seen[identity] = row
                    rec = parse_event_line(row['message'])
                    if rec is None:
                        if any(tid in row['message'] for tid in ids) and '"eventType"' in row['message']:
                            issues.append(f'{region}: unparseable accepted-task JSON event; inspect raw page')
                        continue  # non-event service/error text remains in raw pages
                    if rec.get('taskId') not in ids:
                        continue
                    normalized = normalize_event(rec)
                    if normalized['region'] != region:
                        raise ValueError('worker region disagrees with its source log group')
                    when = timestamp(normalized['timestamp'])
                    if left <= when < right:
                        records.append(rec)  # preserve source fields/runId; collector joins accepted task IDs
            with (output / f'worker-{letter}.jsonl').open('x') as stream:
                for record in records:
                    stream.write(json.dumps(record, allow_nan=False)+'\n')
            if not records:
                issues.append(f'{region}: no accepted-task events in window')
        except Exception as exc:
            issues.append(f'{region}: {exc}')
        reports[region] = dict(events=len(records), cloudWatchIds=len(seen))
    files = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in output.iterdir() if p.is_file()}
    result = dict(runId=run, start=start, end=end, capturedAt=datetime.now(timezone.utc).isoformat(),
                  regions=reports, issues=issues, sha256=files, coverageComplete=False,
                  limitation='Repeated bounded exports handle ingestion delay; no finite wait proves complete logs. Missing evidence remains unknown.')
    (output / 'export-report.json').write_text(json.dumps(result, indent=2)+'\n')
    return result


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--manifest', required=True, help='original client-events.jsonl or {runId,taskIds} JSON')
    p.add_argument('--start', required=True);p.add_argument('--end', required=True)
    p.add_argument('--output', required=True)
    p.add_argument('--aws', action='store_true', help='explicit read-only AWS opt-in; authorized controller only')
    p.add_argument('--passes', type=int, default=3)
    p.add_argument('--settle-seconds', type=float, default=10)
    p.add_argument('--raw-a', nargs='+');p.add_argument('--raw-b', nargs='+')
    a = p.parse_args(argv)
    if a.passes < 1 or a.passes > 10 or not 0 <= a.settle_seconds <= 60:
        p.error('passes 1–10 and settle-seconds 0–60 required')
    if a.aws and (a.raw_a or a.raw_b) or not a.aws and not (a.raw_a and a.raw_b):
        p.error('choose explicit --aws OR both --raw-a/--raw-b offline response files')
    # Validate inputs before constructing any AWS client or reading credentials.
    manifest(a.manifest)
    if timestamp(a.start) >= timestamp(a.end) or Path(a.output).exists():
        p.error('need increasing window and a NEW output directory')
    clients = {}
    def pages(region, left, right):
        if not a.aws:
            for file in a.raw_a if region == 'us-east-1' else a.raw_b:
                yield read_json(Path(file).read_text())
            return
        import boto3
        from botocore.config import Config
        clients[region] = boto3.client('logs', region_name=region,
            config=Config(connect_timeout=3, read_timeout=10, retries={'mode':'standard','total_max_attempts':3}))
        for repetition in range(a.passes):
            if repetition:
                time.sleep(a.settle_seconds)
            yield from clients[region].get_paginator('filter_log_events').paginate(
                logGroupName=LOG_GROUPS[region], startTime=left, endTime=right)
    result = export(a.manifest, a.output, a.start, a.end, pages)
    print(json.dumps(result, indent=2))
    return 1 if result['issues'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
