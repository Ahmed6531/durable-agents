"""Publish the current release, then refresh the Region A Auto Scaling group."""

import argparse
import base64
import binascii
import os
import re
import sys

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from scripts.package import git_version
from scripts.upload import UploadError, check_clean, parse_buckets, publish_release


REGION_A = "us-east-1"
REGION_B = "us-west-2"


def refresh_target(autoscaling, ec2, group_name, version, artifact_bucket):
    groups = autoscaling.describe_auto_scaling_groups(
        AutoScalingGroupNames=[group_name]
    )["AutoScalingGroups"]
    if len(groups) != 1:
        raise UploadError(f"Auto Scaling group {group_name!r} not found in {REGION_A}")
    group = groups[0]
    if not group.get("TargetGroupARNs") or group.get("DesiredCapacity", 0) < 1:
        raise UploadError(f"{group_name} needs an ALB target group and positive desired capacity")
    if "ELB" not in group.get("HealthCheckType", "").split(","):
        raise UploadError(f"{group_name} must use load balancer health checks")

    template = group.get("LaunchTemplate", {})
    template_id, template_version = template.get("LaunchTemplateId"), template.get("Version", "")
    if not template_id or not re.fullmatch(r"[1-9][0-9]*", template_version):
        raise UploadError("the Auto Scaling group must pin a numbered EC2 launch template version")
    entries = ec2.describe_launch_template_versions(
        LaunchTemplateId=template_id, Versions=[template_version]
    )["LaunchTemplateVersions"]
    if len(entries) != 1 or entries[0].get("VersionNumber") != int(template_version):
        raise UploadError("could not resolve the group's pinned launch template version")
    encoded = entries[0]["LaunchTemplateData"].get("UserData", "")
    try:
        user_data = base64.b64decode(encoded, validate=True).decode("utf-8")
    except (binascii.Error, UnicodeError) as err:
        raise UploadError("launch template user data is not readable UTF-8") from err
    for name, expected in (("APP_VERSION", version), ("ARTIFACT_BUCKET", artifact_bucket)):
        assignments = re.findall(rf"^\s*export[ \t]+{name}=(.*)$", user_data, re.MULTILINE)
        if len(assignments) != 1 or assignments[0].strip() not in {
            expected, f"'{expected}'", f'"{expected}"'
        }:
            raise UploadError(f"launch template must export {name}={expected}")
    return {"LaunchTemplateId": template_id, "Version": template_version}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    group = os.environ.get("APP_ASG_NAME")
    parser.add_argument("--group", default=group, required=not group)
    parser.add_argument("--buckets", default=os.environ.get("ARTIFACT_BUCKETS"))
    parser.add_argument("--profile", default=os.environ.get("AWS_PROFILE"))
    args = parser.parse_args(argv)

    try:
        buckets = parse_buckets(args.buckets)
        if set(buckets) != {REGION_A, REGION_B}:
            raise UploadError(f"configure artifact buckets for {REGION_A} and {REGION_B}")
        version = git_version()
        if not version:
            raise UploadError("a Git commit is required to identify the release")
        check_clean()

        session = boto3.Session(profile_name=args.profile)
        autoscaling = session.client("autoscaling", region_name=REGION_A)
        ec2 = session.client("ec2", region_name=REGION_A)
        template = refresh_target(autoscaling, ec2, args.group, version, buckets[REGION_A])
        publish_release(buckets, version, session)
        if refresh_target(autoscaling, ec2, args.group, version, buckets[REGION_A]) != template:
            raise UploadError("the launch template changed during upload; rerun after checking the group")
        refresh = autoscaling.start_instance_refresh(
            AutoScalingGroupName=args.group,
            Strategy="Rolling",
            DesiredConfiguration={"LaunchTemplate": template},
            Preferences={"MinHealthyPercentage": 100, "MaxHealthyPercentage": 200},
        )
    except (UploadError, BotoCoreError, ClientError) as err:
        print(f"deploy-app: {err}", file=sys.stderr)
        return 1

    print(f"APP_VERSION={version}")
    print(f"INSTANCE_REFRESH_ID={refresh['InstanceRefreshId']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
