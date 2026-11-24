# What is deployed right now. Change these in a PR, then Kamel applies.
# app_version = git short SHA of releases/app-<sha>.zip (uploaded with scripts/upload.py)

app_version = "c9c5a36"
# Region A runs 2 instances behind its ALB (the proposal's "2+"): one instance
# crashing or restarting leaves the other serving. The ASG ignores later changes
# to desired capacity, so after applying a change here run restore_region.sh A.
a_desired   = 2

# Experiment setup (#42). Cold standby (A, B): b_desired = 0.
# Warm standby (C): experiment_setup = "C" and b_desired = 1.
# Changing experiment_setup rolls both regions (SETUP is in the user data).
experiment_setup = "B"
b_desired        = 0

# Payment tool Lambdas (#22). Build first with `make package-tools`; if the zip is
# missing, plan fails instead of deleting the functions.
tools_zip = "../build/tools.zip"
