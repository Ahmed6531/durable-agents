# #5 Network in both regions. CIDRs do not overlap, in case we ever peer them.

module "network_a" {
  source    = "./modules/network"
  providers = { aws = aws.a }
  suffix    = "use1"
  cidr      = "10.10.0.0/16"
}

module "network_b" {
  source    = "./modules/network"
  providers = { aws = aws.b }
  suffix    = "usw2"
  cidr      = "10.20.0.0/16"
}
