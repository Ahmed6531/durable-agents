"""make upload tests against a fake S3 (moto). No AWS account needed."""

import hashlib
import zipfile

import boto3
import pytest
from moto import mock_aws

from scripts import upload
from scripts.package import build_zip, files_to_package
from scripts.upload import UploadError, dirty_files, parse_buckets, upload_all, upload_one

BUCKETS = {"us-east-1": "artifacts-a", "us-west-2": "artifacts-b"}
KEY = "releases/app-abc1234.zip"


@pytest.fixture
def s3(monkeypatch):
    for key, value in {"AWS_ACCESS_KEY_ID": "testing", "AWS_SECRET_ACCESS_KEY": "testing",
                       "AWS_SESSION_TOKEN": "testing", "AWS_DEFAULT_REGION": "us-east-1"}.items():
        monkeypatch.setenv(key, value)
    with mock_aws():
        clients = {}
        for region, bucket in BUCKETS.items():
            c = boto3.client("s3", region_name=region)
            if region == "us-east-1":
                c.create_bucket(Bucket=bucket)
            else:
                c.create_bucket(Bucket=bucket,
                                CreateBucketConfiguration={"LocationConstraint": region})
            clients[region] = c
        yield clients


@pytest.fixture
def app_zip(tmp_path):
    (tmp_path / "service").mkdir()
    (tmp_path / "service" / "app.py").write_text("print('hi')\n")
    (tmp_path / "requirements.txt").write_text("fastapi\n")
    return build_zip(str(tmp_path / "build" / "app-abc1234.zip"), root=str(tmp_path))


def test_uploads_same_zip_to_both_regions(s3, app_zip):
    results = upload_all(BUCKETS, app_zip, "abc1234", lambda r: s3[r])
    assert results == {"us-east-1": "uploaded", "us-west-2": "uploaded"}
    local = open(app_zip, "rb").read()
    for region, bucket in BUCKETS.items():
        obj = s3[region].get_object(Bucket=bucket, Key=KEY)
        assert obj["Body"].read() == local
        assert obj["Metadata"]["sha256"] == hashlib.sha256(local).hexdigest()
        assert obj["Metadata"]["git-sha"] == "abc1234"


def test_second_run_skips_and_does_not_overwrite(s3, app_zip):
    upload_all(BUCKETS, app_zip, "abc1234", lambda r: s3[r])
    before = s3["us-east-1"].head_object(Bucket="artifacts-a", Key=KEY)["LastModified"]
    results = upload_all(BUCKETS, app_zip, "abc1234", lambda r: s3[r])
    assert results == {"us-east-1": "already there", "us-west-2": "already there"}
    assert s3["us-east-1"].head_object(Bucket="artifacts-a", Key=KEY)["LastModified"] == before


def test_refuses_to_overwrite_different_content(s3, app_zip):
    s3["us-east-1"].put_object(Bucket="artifacts-a", Key=KEY, Body=b"something else")
    with pytest.raises(UploadError, match="DIFFERENT"):
        upload_one(s3["us-east-1"], "artifacts-a", KEY, app_zip, "abc1234")
    body = s3["us-east-1"].get_object(Bucket="artifacts-a", Key=KEY)["Body"].read()
    assert body == b"something else"


def test_one_region_failing_still_uploads_the_other(s3, app_zip):
    buckets = {"us-east-1": "artifacts-a", "us-west-2": "missing-bucket"}
    with pytest.raises(UploadError, match="us-west-2"):
        upload_all(buckets, app_zip, "abc1234", lambda r: s3[r])
    assert s3["us-east-1"].head_object(Bucket="artifacts-a", Key=KEY)
    # fixing the bucket and re-running finishes the job, skipping region A
    results = upload_all(BUCKETS, app_zip, "abc1234", lambda r: s3[r])
    assert results == {"us-east-1": "already there", "us-west-2": "uploaded"}


def test_parse_buckets():
    assert parse_buckets(" us-east-1=a , us-west-2=b ") == {"us-east-1": "a", "us-west-2": "b"}
    for bad in ("", None, "us-east-1", "us-east-1=", "=b"):
        with pytest.raises(UploadError):
            parse_buckets(bad)


def test_dirty_files():
    assert dirty_files("") == []
    assert dirty_files("?? make.ps1\n?? notes.txt\n") == []          # untracked, not packaged
    assert dirty_files("?? service/new.py\n") == ["service/new.py"]  # would go in the zip
    assert dirty_files(" M README.md\n") == ["README.md"]            # tracked change
    assert dirty_files("M  service/app.py\n") == ["service/app.py"]  # staged change


def test_main_refuses_without_a_commit(monkeypatch, capsys):
    monkeypatch.setattr(upload, "git_version", lambda: None)
    assert upload.main(["--buckets", "us-east-1=a"]) == 1
    assert "no git commit" in capsys.readouterr().err


def test_zip_is_reproducible_and_clean(tmp_path):
    (tmp_path / "service" / "__pycache__").mkdir(parents=True)
    (tmp_path / "service" / "app.py").write_bytes(b"x = 1\r\n")
    (tmp_path / "service" / "__pycache__" / "app.cpython-311.pyc").write_bytes(b"junk")
    (tmp_path / "deploy").mkdir()
    (tmp_path / "deploy" / "bootstrap.sh").write_bytes(b"#!/bin/bash\r\necho hi\r\n")
    (tmp_path / "requirements.txt").write_text("fastapi\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_x.py").write_text("")

    a = build_zip(str(tmp_path / "a.zip"), root=str(tmp_path))
    b = build_zip(str(tmp_path / "b.zip"), root=str(tmp_path))
    assert open(a, "rb").read() == open(b, "rb").read()      # same files -> same bytes

    assert files_to_package(str(tmp_path)) == [
        "deploy/bootstrap.sh", "requirements.txt", "service/app.py"]   # no tests, no .pyc
    with zipfile.ZipFile(a) as z:
        assert z.read("deploy/bootstrap.sh") == b"#!/bin/bash\necho hi\n"   # LF for bash
        assert (z.getinfo("deploy/bootstrap.sh").external_attr >> 16) & 0o777 == 0o755
