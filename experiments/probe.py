"""Measure /health from one client; standard library only, no AWS credentials."""
import argparse
import csv
import json
import math
import sys
import time
from datetime import datetime, timezone
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import urlopen

COLUMNS = ("timestamp", "completedAt", "runId", "sequence", "url", "statusCode",
           "success", "region", "latencyMs", "error")


def health_url(url):
    parts = urlsplit(url)
    if (parts.scheme not in ("http", "https") or not parts.hostname
            or parts.username is not None or parts.password is not None
            or parts.query or parts.fragment):
        raise ValueError("URL must be an HTTP(S) base URL or /health URL without credentials, query or fragment")
    parts.port  # Validate malformed ports before opening the output file.
    path = parts.path.rstrip("/")
    if not path.endswith("/health"):
        path += "/health"
    return urlunsplit((parts.scheme, parts.netloc, path, "", ""))


def _reject_json_constant(value):
    raise ValueError(f"invalid JSON constant: {value}")


def probe_once(url, timeout, run_id, sequence):
    row = dict.fromkeys(COLUMNS, "")
    row.update(timestamp=datetime.now(timezone.utc).isoformat(), runId=run_id,
               sequence=sequence, url=url, success=False)
    started = time.monotonic()
    try:
        try:
            response = urlopen(url, timeout=timeout)
        except HTTPError as exc:
            response = exc  # Non-200 responses are observations too.
        with response:
            row["statusCode"] = response.code
            body = response.read(65_537)
            # read(size) can return a truncated Content-Length body without raising.
            remaining = getattr(response, "length", 0)
        if len(body) > 65_536:
            row["error"] = "response_too_large"
        elif remaining:
            row["error"] = "incomplete_response"
        else:
            try:
                payload = json.loads(body, parse_constant=_reject_json_constant)
            except (ValueError, UnicodeError, RecursionError):
                row["error"] = "malformed_json"
            else:
                region = payload.get("region") if isinstance(payload, dict) else None
                if isinstance(region, str) and region.strip():
                    try:
                        region.encode("utf-8")
                    except UnicodeError:
                        row["error"] = "invalid_region"
                    else:
                        row["region"] = region
                else:
                    row["error"] = "missing_region"
        if row["statusCode"] != 200:
            row["error"] = f"http_{row['statusCode']}" + (
                f";{row['error']}" if row["error"] else "")
        row["success"] = row["statusCode"] == 200 and not row["error"]
    except (URLError, OSError, HTTPException) as exc:
        row["error"] = f"{type(exc).__name__}: {exc}"
    except KeyboardInterrupt:
        row["error"] = "interrupted"
    finally:
        row["completedAt"] = datetime.now(timezone.utc).isoformat()
        row["latencyMs"] = round((time.monotonic() - started) * 1000, 3)
    return row


def run_probe(url, output, *, interval=1.0, duration=None, count=None,
              timeout=2.0, run_id="local"):
    """Write and flush every attempt. Stop at the earliest supplied limit.

    Output must not already exist. Interrupts propagate after flushing any active
    request row; the CLI handles them with exit code 130.
    """
    url = health_url(url)
    for name, value in (("interval", interval), ("timeout", timeout), ("duration", duration)):
        if value is None and name == "duration":
            continue
        if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
            raise ValueError(f"{name} must be finite and positive")
    if count is not None and (type(count) is not int or count <= 0):
        raise ValueError("count must be a positive integer")
    if duration is None and count is None:
        raise ValueError("provide duration or count")
    if not isinstance(run_id, str) or not run_id.strip():
        raise ValueError("run_id must be a nonempty string")
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=COLUMNS)
        writer.writeheader()
        stream.flush()
        started = time.monotonic()
        deadline = started + duration if duration is not None else math.inf
        next_request, written = started, 0
        while (count is None or written < count) and time.monotonic() < deadline:
            delay = min(next_request, deadline) - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            if time.monotonic() >= deadline:
                break
            request_start = time.monotonic()
            row = probe_once(url, timeout, run_id, written + 1)
            row["success"] = str(row["success"]).lower()
            writer.writerow(row)
            stream.flush()
            written += 1
            if row["error"] == "interrupted":
                raise KeyboardInterrupt
            # Slow requests do not cause overlapping probes or catch-up bursts.
            next_request = max(request_start + interval, time.monotonic())
    return written


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument("--interval", type=float, default=1.0)
    parser.add_argument("--duration", type=float, help="seconds in which to start requests")
    parser.add_argument("--count", type=int, help="maximum number of requests")
    parser.add_argument("--timeout", type=float, default=2.0, help="socket timeout in seconds")
    parser.add_argument("--run-id", default="local")
    parser.add_argument("--output", required=True)
    args = parser.parse_args(argv)
    try:
        run_probe(args.url, args.output, interval=args.interval, duration=args.duration,
                  count=args.count, timeout=args.timeout, run_id=args.run_id)
    except ValueError as exc:
        parser.error(str(exc))
    except KeyboardInterrupt:
        print("Probe interrupted; recorded rows preserved.", file=sys.stderr)
        return 130
    except OSError as exc:
        print(f"Probe output failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
