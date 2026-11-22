# #13 Data layer.
# agent_state: Global Table in A with a replica in B (contracts §2). The status index
# lets the 30 s recovery job query RUNNING tasks instead of scanning (plan correction 7).

resource "aws_dynamodb_table" "state" {
  provider     = aws.a
  name         = "agent_state"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "PK"
  range_key    = "SK"

  attribute {
    name = "PK"
    type = "S"
  }
  attribute {
    name = "SK"
    type = "S"
  }
  attribute {
    name = "status"
    type = "S"
  }

  # Only task items carry `status`, so this index holds task items only.
  global_secondary_index {
    name            = "status-index"
    projection_type = "ALL"
    key_schema {
      attribute_name = "status"
      key_type       = "HASH"
    }
  }

  # Global Tables replicate through streams.
  stream_enabled   = true
  stream_view_type = "NEW_AND_OLD_IMAGES"

  replica {
    region_name = "us-west-2"
  }
}

# Queues, SSM parameters and the artifact bucket, once per region.
module "regional_a" {
  source    = "./modules/regional"
  providers = { aws = aws.a }
  suffix    = "use1"
}

module "regional_b" {
  source    = "./modules/regional"
  providers = { aws = aws.b }
  suffix    = "usw2"
}
