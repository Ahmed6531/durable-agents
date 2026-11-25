"""Upload the app zip to the artifact bucket in EVERY region.

    python -m scripts.upload --buckets us-east-1=<bucket A>,us-west-2=<bucket B> --profile durable

(or set ARTIFACT_BUCKETS and AWS_PROFILE instead of the flags)

Steps:
  1. Refuse if the code differs from the commit (the version would lie).
  2. Build build/app-<version>.zip (reproducible, see scripts/package.py).
  3. For each region: if releases/app-<version>.zip already exists, check it is
     the same bytes and skip it (never overwrite); otherwise upload it.
  4. Verify each upload (size + SHA-256) and print APP_VERSION for the launch template.

Why every region: each region boots only from its own bucket, so region B can
start new machines while region A is down.

Safe to re-run: regions that already have the version are skipped, so after a
partial failure you just run it again.
"""

import argparse
import base64
import hashlib
import os
import subprocess
import sys

from scripts.package import PACKAGE_PATHS, build_zip, git_version


class UploadError(Exception):
    pass


def parse_buckets(text):
    """'us-east-1=bucket-a,us-west-2=bucket-b' -> {'us-east-1': 'bucket-a', ...}"""
    buckets = {}
    for part in filter(None, (p.strip() for p in (text or "").split(","))):
        region, sep, bucket = part.partition("=")
        if not sep or not region.strip() or not bucket.strip():
            raise UploadError(f"bad bucket entry {part!r}, expected region=bucket")
        buckets[region.strip()] = bucket.strip()
    if not buckets:
        raise UploadError("no buckets given: use --buckets or ARTIFACT_BUCKETS "
                          "(e.g. us-east-1=bucket-a,us-west-2=bucket-b)")
    return buckets


def dirty_files(porcelain):
    """Files from `git status --porcelain` that would make the zip differ from the commit:
    any change to a tracked file, or an untracked file inside a packaged path."""
    dirty = []
    for line in porcelain.splitlines():
        if not line.strip():
            continue
        code, path = line[:2], line[3:].strip().strip('"')
        if code == "??":
            if any(path == p or path.startswith(p + "/") for p in PACKAGE_PATHS):
                dirty.append(path)
        else:
            dirty.append(path)
    return dirty


def check_clean(cwd="."):
    try:
        out = subprocess.run(["git", "status", "--porcelain"], cwd=cwd,
                             capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError) as err:
        raise UploadError(f"cannot run git status: {err}")
    dirty = dirty_files(out)
    if dirty:
        raise UploadError("uncommitted changes, commit them first so the version matches "
                          "the code:\n  " + "\n  ".join(dirty))


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _head(s3, bucket, key):
    from botocore.exceptions import ClientError

    try:
        return s3.head_object(Bucket=bucket, Key=key)
    except ClientError as err:
        if err.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
            return None
        raise


def _matches(head, size, sha256):
    return (head["ContentLength"] == size
            and head.get("Metadata", {}).get("sha256") == sha256)


def upload_one(s3, bucket, key, zip_path, version):
    """Upload zip_path to s3://bucket/key unless it is already there.
    Returns 'uploaded' or 'already there'. Never overwrites."""
    size, sha256 = os.path.getsize(zip_path), sha256_of(zip_path)

    existing = _head(s3, bucket, key)
    if existing is not None:
        if _matches(existing, size, sha256):
            return "already there"
        raise UploadError(f"s3://{bucket}/{key} already exists with DIFFERENT content; "
                          "refusing to overwrite a released version")

    with open(zip_path, "rb") as f:
        data = f.read()
    s3.put_object(
        Bucket=bucket, Key=key, Body=data,
        # S3 recomputes the MD5 and rejects the upload if a byte got corrupted on the way
        ContentMD5=base64.b64encode(hashlib.md5(data).digest()).decode(),
        ContentType="application/zip",
        Metadata={"sha256": sha256, "git-sha": version},
    )

    # Read back what S3 stored, so a broken upload fails here and not at boot time
    stored = _head(s3, bucket, key)
    if stored is None or not _matches(stored, size, sha256):
        raise UploadError(f"verify failed for s3://{bucket}/{key}")
    return "uploaded"


def upload_all(buckets, zip_path, version, client_for):
    """client_for(region) -> boto3 S3 client. Tries every region, then reports."""
    key = f"releases/app-{version}.zip"
    results, failures = {}, {}
    for region, bucket in buckets.items():
        try:
            results[region] = upload_one(client_for(region), bucket, key, zip_path, version)
            print(f"  {region}: s3://{bucket}/{key}  {results[region]}")
        except Exception as err:   # keep going: the other regions still get the zip
            failures[region] = err
            print(f"  {region}: s3://{bucket}/{key}  FAILED: {err}", file=sys.stderr)
    if failures:
        raise UploadError(f"upload failed in {', '.join(failures)}; fix it and run again "
                          "(regions that already have this version are skipped)")
    return results


def publish_release(buckets, version, session):
    zip_path = build_zip(f"build/app-{version}.zip")
    print(f"Built {zip_path} (sha256 {sha256_of(zip_path)[:12]}...)")
    return upload_all(buckets, zip_path, version, lambda r: session.client("s3", region_name=r))


def main(argv=None):
    p = argparse.ArgumentParser(description="Upload the app zip to every region's artifact bucket.")
    p.add_argument("--buckets", default=os.environ.get("ARTIFACT_BUCKETS"),
                   help="region=bucket,region=bucket (default: $ARTIFACT_BUCKETS)")
    p.add_argument("--profile", default=os.environ.get("AWS_PROFILE"),
                   help="AWS profile, e.g. durable (default: $AWS_PROFILE)")
    args = p.parse_args(argv)

    try:
        buckets = parse_buckets(args.buckets)
        version = git_version()
        if not version:
            raise UploadError("no git commit yet: commit first, the version is the commit SHA")
        check_clean()

        import boto3

        session = boto3.Session(profile_name=args.profile)
        publish_release(buckets, version, session)
    except UploadError as err:
        print(f"upload: {err}", file=sys.stderr)
        return 1

    print(f"APP_VERSION={version}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
