variable "region" {
  type    = string
  default = "us-east-1"
}

variable "db_host" {
  type = string
}

variable "db_port" {
  type    = number
  default = 5432
}

variable "db_name" {
  type    = string
  default = "app"
}

variable "db_username" {
  type = string
}

variable "db_initial_password" {
  type        = string
  sensitive   = true
  description = "Seeds version 1 only. Rotation replaces it immediately."
}

variable "rotation_days" {
  type    = number
  default = 30
}

variable "vpc_subnet_ids" {
  type        = list(string)
  description = "Private subnets that can reach the database."
}

variable "vpc_security_group_ids" {
  type = list(string)
}
