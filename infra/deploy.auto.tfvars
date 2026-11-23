# What is deployed right now. Change these in a PR, then Kamel applies.
# app_version = git short SHA of releases/app-<sha>.zip (uploaded with scripts/upload.py)

app_version = "6bcad7e"
a_desired   = 1

# Payment tool Lambdas (#22). Build first with `make package-tools`; if the zip is
# missing, plan fails instead of deleting the functions.
tools_zip = "../build/tools.zip"
