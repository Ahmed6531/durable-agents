# What is deployed right now. Change these in a PR, then Kamel applies.
# app_version = git short SHA of releases/app-<sha>.zip (uploaded with scripts/upload.py)

app_version = "2880363"
# Region A runs 2 instances behind its ALB (the proposal's "2+"): one instance
# crashing or restarting leaves the other serving. The ASG ignores later changes
# to desired capacity, so after applying a change here run restore_region.sh A.
a_desired = 2

# Upper bound for backlog scale-out in each region. Set to 2 during the Day 7
# grid so every run has the same instance count (no releases then: a release
# needs headroom above 2 to start new instances before stopping old ones).
max_instances = 4

# Experiment setup (#42). Cold standby (A, B): b_desired = 0.
# Warm standby (C): experiment_setup = "C" and b_desired = 1.
# Changing experiment_setup rolls both regions (SETUP is in the user data).
experiment_setup = "C"
model_mode       = "stub" # "bedrock" for the Bedrock runs (#46, #51); rolls both regions like a setup change
b_desired        = 1

# Payment tool Lambdas (#22). Build first with `make package-tools`; if the zip is
# missing, plan fails instead of deleting the functions.
tools_zip = "../build/tools.zip"
