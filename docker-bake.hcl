# Docker Bake file for building images with proper dependency ordering
# Usage: docker buildx bake

group "default" {
  targets = ["python-base", "bullseye-base", "gobgp-unified", "frr-unified", "exabgp-unified", "host-netknight", "netflow-tap", "container-manager", "monitoring"]
}

group "base" {
  targets = ["python-base", "bullseye-base"]
}

group "daemons" {
  targets = ["gobgp-unified", "frr-unified", "exabgp-unified", "host-netknight", "netflow-tap"]
}

group "services" {
  targets = ["container-manager", "monitoring"]
}

# Base images
target "python-base" {
  context = "./images/python-base"
  dockerfile = "dockerfile"
  tags = ["python-base:latest"]
}

target "bullseye-base" {
  context = "./images/bullseye-base"
  dockerfile = "dockerfile"
  tags = ["bullseye-base:latest"]
}

# Daemon images (depend on base images)
target "gobgp-unified" {
  context = "."
  dockerfile = "images/gobgp-unified/dockerfile"
  tags = ["gobgp-unified:latest"]
  contexts = {
    python-base = "target:python-base"
  }
}

target "frr-unified" {
  context = "."
  dockerfile = "images/frr-unified/dockerfile"
  tags = ["frr-unified:latest"]
  contexts = {
    bullseye-base = "target:bullseye-base"
  }
}

target "exabgp-unified" {
  context = "."
  dockerfile = "images/exabgp-unified/dockerfile"
  tags = ["exabgp-unified:latest"]
  contexts = {
    python-base = "target:python-base"
  }
}

target "host-netknight" {
  context = "."
  dockerfile = "images/host-netknight/dockerfile"
  tags = ["host-netknight:latest"]
  contexts = {
    python-base = "target:python-base"
  }
}

# NetFlow tap: the sidecar that exports flows for a node's interface (a containerlab node or a Docker-run container)
target "netflow-tap" {
  context = "./images/netflow-tap"
  dockerfile = "Dockerfile"
  tags = ["netflow-tap:latest"]
}

# Service images
target "container-manager" {
  context = "./services/api-container"
  dockerfile = "Dockerfile"
  tags = ["net_test_toy-container-manager:latest"]
}

target "monitoring" {
  context = "./services/api-monitoring"
  dockerfile = "Dockerfile"
  tags = ["net_test_toy-monitoring:latest"]
}
