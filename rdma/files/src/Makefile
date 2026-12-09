# Build the example RDMA programs (inside an endpoint container).
#
#   docker exec -it rdma-a bash -c 'cd /src && make'

CFLAGS  := -O2 -Wall -Wextra -g
LDLIBS  := -lrdmacm -libverbs

PROGS := rdma_pingpong rdma_write

all: $(PROGS)

# Two-sided SEND/RECV: both sides post work requests.
rdma_pingpong: rdma_pingpong.c
	$(CC) $(CFLAGS) -o $@ $< $(LDLIBS)

# One-sided RDMA WRITE: the server posts nothing for the transfer.
rdma_write: rdma_write.c
	$(CC) $(CFLAGS) -o $@ $< $(LDLIBS)

clean:
	rm -f $(PROGS)

.PHONY: all clean
