# Endpoint container for the RDMA lab.
#
# Contains the verbs userspace and benchmark tools. The kernel module
# (rdma_rxe) lives on the host VM; the container gets a device via the
# bind-mounted /dev/infiniband plus the device-cgroup rules that
# rdma-lab-up applies.
FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
      rdma-core \
      ibverbs-utils \
      rdmacm-utils \
      perftest \
      infiniband-diags \
      libibverbs-dev \
      librdmacm-dev \
      build-essential \
      pkg-config \
      gdb \
      strace \
      procps \
      iproute2 \
      iputils-ping \
      tcpdump \
      vim \
      tini \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /src
ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["sleep", "infinity"]
