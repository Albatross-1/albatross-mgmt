terraform {
  required_version = ">= 1.11, < 2.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.47"
    }
  }
}

variable "existing_vpc_id" {
  type = string
}

variable "project" {
  type = string
}

variable "aws_region" {
  type = string
}

provider "aws" {
  region = var.aws_region
}

data "aws_vpc" "selected" {
  id = var.existing_vpc_id
}

resource "aws_security_group" "managed" {
  name        = "${var.project}-managed"
  description = "Albatross managed security group without ingress rules"
  vpc_id      = data.aws_vpc.selected.id

  tags = {
    Project = var.project
  }
}
