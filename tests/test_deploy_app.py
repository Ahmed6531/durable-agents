import base64
from unittest.mock import Mock

import pytest

from scripts import deploy_app
from scripts.upload import UploadError


@pytest.fixture
def deployment(monkeypatch):
    session, autoscaling, ec2 = Mock(), Mock(), Mock()
    session.client.side_effect = lambda service, **_: {"autoscaling": autoscaling, "ec2": ec2}[service]
    autoscaling.describe_auto_scaling_groups.return_value = {
        "AutoScalingGroups": [{
            "DesiredCapacity": 1, "TargetGroupARNs": ["target"], "HealthCheckType": "ELB",
            "LaunchTemplate": {"LaunchTemplateId": "lt-test", "Version": "3"},
        }],
    }
    ec2.describe_launch_template_versions.return_value = {
        "LaunchTemplateVersions": [{
            "VersionNumber": 3,
            "LaunchTemplateData": {
                "UserData": base64.b64encode(
                    b'#!/bin/bash\nexport APP_VERSION=abc1234\nexport ARTIFACT_BUCKET="release-a"\n'
                ).decode(),
            },
        }],
    }
    autoscaling.start_instance_refresh.return_value = {"InstanceRefreshId": "refresh-test"}
    upload = Mock()
    order = Mock()
    order.attach_mock(upload, "upload")
    order.attach_mock(autoscaling.start_instance_refresh, "refresh")
    monkeypatch.setattr(deploy_app.boto3, "Session", lambda **_: session)
    monkeypatch.setattr(deploy_app, "git_version", lambda: "abc1234")
    monkeypatch.setattr(deploy_app, "check_clean", lambda: None)
    monkeypatch.setattr(deploy_app, "publish_release", upload)
    args = ["--group", "agent-use1", "--buckets", "us-east-1=release-a,us-west-2=release-b"]
    return args, autoscaling, ec2, upload, order


def test_upload_completes_before_refresh(deployment, capsys):
    args, autoscaling, _, _, order = deployment
    assert deploy_app.main(args) == 0
    assert [call[0] for call in order.mock_calls] == ["upload", "refresh"]
    autoscaling.start_instance_refresh.assert_called_once_with(
        AutoScalingGroupName="agent-use1", Strategy="Rolling",
        DesiredConfiguration={"LaunchTemplate": {"LaunchTemplateId": "lt-test", "Version": "3"}},
        Preferences={"MinHealthyPercentage": 100, "MaxHealthyPercentage": 200},
    )
    assert "INSTANCE_REFRESH_ID=refresh-test" in capsys.readouterr().out


def test_failed_upload_never_starts_refresh(deployment):
    args, autoscaling, _, upload, _ = deployment
    upload.side_effect = UploadError("one bucket failed")
    assert deploy_app.main(args) == 1
    autoscaling.start_instance_refresh.assert_not_called()


def test_wrong_release_is_rejected_before_upload(deployment):
    args, autoscaling, ec2, upload, _ = deployment
    ec2.describe_launch_template_versions.return_value["LaunchTemplateVersions"][0]["LaunchTemplateData"][
        "UserData"
    ] = base64.b64encode(b"export APP_VERSION=wrong\nexport ARTIFACT_BUCKET=release-a\n").decode()
    assert deploy_app.main(args) == 1
    upload.assert_not_called()
    autoscaling.start_instance_refresh.assert_not_called()
