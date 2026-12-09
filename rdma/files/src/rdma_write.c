/*
 * rdma_write.c — one-sided RDMA WRITE.
 *
 *   server:  ./rdma_write -l
 *   client:  ./rdma_write -s 10.55.0.1
 *
 * Build:  gcc -O2 -Wall -o rdma_write rdma_write.c -lrdmacm -libverbs
 *
 * This is the program to read if you want to understand what makes RDMA
 * different from sockets. Compare it with rdma_pingpong.c (two-sided
 * SEND/RECV) and note what the SERVER does during the transfer:
 *
 *     nothing.
 *
 * The server posts no receive, polls no completion, and its CPU is never
 * involved. It hands the client an address and a key, then sleeps. The
 * client writes directly into the server's memory, and the server only
 * discovers the data arrived by looking at its own buffer afterwards.
 *
 * That is the whole idea: "remote direct memory access". The receiving
 * CPU is not a participant in the data path.
 *
 * The mechanics that make it work:
 *
 *   1. The server registers memory with IBV_ACCESS_REMOTE_WRITE. Without
 *      that flag the NIC will refuse writes to the region.
 *   2. Registration returns an rkey — a capability. The server sends its
 *      buffer address + rkey to the client over the connection.
 *   3. The client posts IBV_WR_RDMA_WRITE with wr.rdma.remote_addr and
 *      wr.rdma.rkey set. Those two fields are the difference between a
 *      send and a write.
 *
 * Note the security model: an rkey is a bearer token for a memory region.
 * Anyone holding it can write to that memory. This is why real
 * deployments care a great deal about who is on the fabric.
 */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <getopt.h>
#include <arpa/inet.h>
#include <netdb.h>
#include <rdma/rdma_cma.h>
#include <infiniband/verbs.h>

#define BUF_SIZE 4096

/*
 * What the server tells the client about its memory region. Sent over the
 * wire, so the fields are fixed-width and byte order is explicit.
 */
struct region_info {
	uint64_t addr; /* virtual address of the remote buffer */
	uint32_t rkey; /* remote key authorising access to it  */
	uint32_t len;
};

struct context {
	struct rdma_event_channel *ec;
	struct rdma_cm_id	  *id;
	struct ibv_pd		  *pd;
	struct ibv_cq		  *cq;
	struct ibv_mr		  *mr;
	char			  *buf;
};

static void die(const char *what)
{
	fprintf(stderr, "error: %s failed\n", what);
	exit(1);
}

static void setup_resources(struct context *ctx, int access)
{
	ctx->pd = ibv_alloc_pd(ctx->id->verbs);
	if (!ctx->pd)
		die("ibv_alloc_pd");

	ctx->cq = ibv_create_cq(ctx->id->verbs, 16, NULL, NULL, 0);
	if (!ctx->cq)
		die("ibv_create_cq");

	ctx->buf = calloc(1, BUF_SIZE);
	if (!ctx->buf)
		die("calloc");

	/*
	 * The access flags are the crux. The server passes REMOTE_WRITE so
	 * that a peer holding the rkey may write here without the server
	 * posting anything. LOCAL_WRITE is required alongside it.
	 */
	ctx->mr = ibv_reg_mr(ctx->pd, ctx->buf, BUF_SIZE, access);
	if (!ctx->mr)
		die("ibv_reg_mr");

	struct ibv_qp_init_attr qp_attr = {
	    .send_cq = ctx->cq,
	    .recv_cq = ctx->cq,
	    .qp_type = IBV_QPT_RC,
	    .cap =
		{
		    .max_send_wr = 16,
		    .max_recv_wr = 16,
		    .max_send_sge = 1,
		    .max_recv_sge = 1,
		},
	};
	if (rdma_create_qp(ctx->id, ctx->pd, &qp_attr))
		die("rdma_create_qp");
}

static void wait_completion(struct context *ctx, const char *what)
{
	struct ibv_wc wc;
	int	      n;

	do {
		n = ibv_poll_cq(ctx->cq, 1, &wc);
	} while (n == 0);

	if (n < 0)
		die("ibv_poll_cq");
	if (wc.status != IBV_WC_SUCCESS) {
		fprintf(stderr, "error: %s: %s (%d)\n", what, ibv_wc_status_str(wc.status),
			wc.status);
		exit(1);
	}
}

static void run_server(const char *port)
{
	struct context	      ctx = {0};
	struct rdma_cm_event *ev;
	struct rdma_cm_id    *listener;
	struct addrinfo	      hints = {.ai_flags = AI_PASSIVE}, *res;

	ctx.ec = rdma_create_event_channel();
	if (!ctx.ec || rdma_create_id(ctx.ec, &listener, NULL, RDMA_PS_TCP))
		die("rdma_create_id");
	if (getaddrinfo(NULL, port, &hints, &res))
		die("getaddrinfo");
	if (rdma_bind_addr(listener, res->ai_addr) || rdma_listen(listener, 1))
		die("rdma_bind/listen");
	freeaddrinfo(res);

	printf("server: listening on port %s\n", port);
	if (rdma_get_cm_event(ctx.ec, &ev))
		die("rdma_get_cm_event");
	ctx.id = ev->id;
	rdma_ack_cm_event(ev);

	/* REMOTE_WRITE is what allows the client to write into this buffer. */
	setup_resources(&ctx, IBV_ACCESS_LOCAL_WRITE | IBV_ACCESS_REMOTE_WRITE);

	strcpy(ctx.buf, "<empty>");
	printf("server: buffer before  = \"%s\"\n", ctx.buf);

	/*
	 * A receive for the client's "done" doorbell. It must be posted
	 * before accept (an RC receive has to be waiting before the peer
	 * sends), and it needs its own buffer — reusing the region-info
	 * buffer would have this receive consumed by the wrong message.
	 */
	static char    doorbell[16];
	struct ibv_mr *db_mr =
	    ibv_reg_mr(ctx.pd, doorbell, sizeof(doorbell), IBV_ACCESS_LOCAL_WRITE);
	if (!db_mr)
		die("ibv_reg_mr(doorbell)");
	{
		struct ibv_sge sge = {
		    .addr = (uintptr_t)doorbell,
		    .length = sizeof(doorbell),
		    .lkey = db_mr->lkey,
		};
		struct ibv_recv_wr  wr = {.wr_id = 1, .sg_list = &sge, .num_sge = 1};
		struct ibv_recv_wr *bad;
		if (ibv_post_recv(ctx.id->qp, &wr, &bad))
			die("ibv_post_recv(doorbell)");
	}

	struct rdma_conn_param cp = {.initiator_depth = 1, .responder_resources = 1};
	if (rdma_accept(ctx.id, &cp))
		die("rdma_accept");
	if (rdma_get_cm_event(ctx.ec, &ev))
		die("rdma_get_cm_event");
	rdma_ack_cm_event(ev);

	/* Hand the client the address and key for our buffer. */
	struct region_info out = {
	    .addr = htobe64((uintptr_t)ctx.buf),
	    .rkey = htonl(ctx.mr->rkey),
	    .len = htonl(BUF_SIZE),
	};
	struct ibv_mr *info_mr = ibv_reg_mr(ctx.pd, &out, sizeof(out), IBV_ACCESS_LOCAL_WRITE);
	if (!info_mr)
		die("ibv_reg_mr(info)");
	struct ibv_sge sge = {
	    .addr = (uintptr_t)&out,
	    .length = sizeof(out),
	    .lkey = info_mr->lkey,
	};
	struct ibv_send_wr wr = {
	    .wr_id = 3,
	    .sg_list = &sge,
	    .num_sge = 1,
	    .opcode = IBV_WR_SEND,
	    .send_flags = IBV_SEND_SIGNALED,
	};
	struct ibv_send_wr *bad;
	if (ibv_post_send(ctx.id->qp, &wr, &bad))
		die("ibv_post_send(info)");
	wait_completion(&ctx, "send region info");
	printf("server: sent rkey=0x%x addr=%p — now doing nothing at all\n", ctx.mr->rkey,
	       (void *)ctx.buf);

	/*
	 * The transfer happens here, and the server takes no part in it.
	 * The only reason we wait for a message is so the program knows
	 * when to look; the WRITE itself needed nothing from this side.
	 */
	wait_completion(&ctx, "recv done-notification");

	printf("server: buffer after   = \"%s\"\n", ctx.buf);
	printf("server: (never posted a receive for that data)\n");

	rdma_disconnect(ctx.id);
}

static void run_client(const char *host, const char *port)
{
	struct context		  ctx = {0};
	struct rdma_cm_event	 *ev;
	struct addrinfo		 *res;
	static struct region_info info;

	ctx.ec = rdma_create_event_channel();
	if (!ctx.ec || rdma_create_id(ctx.ec, &ctx.id, NULL, RDMA_PS_TCP))
		die("rdma_create_id");
	if (getaddrinfo(host, port, NULL, &res))
		die("getaddrinfo");
	if (rdma_resolve_addr(ctx.id, NULL, res->ai_addr, 2000))
		die("rdma_resolve_addr");
	freeaddrinfo(res);
	if (rdma_get_cm_event(ctx.ec, &ev))
		die("rdma_get_cm_event");
	rdma_ack_cm_event(ev);
	if (rdma_resolve_route(ctx.id, 2000))
		die("rdma_resolve_route");
	if (rdma_get_cm_event(ctx.ec, &ev))
		die("rdma_get_cm_event");
	rdma_ack_cm_event(ev);

	setup_resources(&ctx, IBV_ACCESS_LOCAL_WRITE);

	/* Receive the server's region info before connecting. */
	struct ibv_mr *info_mr = ibv_reg_mr(ctx.pd, &info, sizeof(info), IBV_ACCESS_LOCAL_WRITE);
	if (!info_mr)
		die("ibv_reg_mr(info)");
	struct ibv_sge isge = {
	    .addr = (uintptr_t)&info,
	    .length = sizeof(info),
	    .lkey = info_mr->lkey,
	};
	struct ibv_recv_wr  iwr = {.wr_id = 4, .sg_list = &isge, .num_sge = 1};
	struct ibv_recv_wr *ibad;
	if (ibv_post_recv(ctx.id->qp, &iwr, &ibad))
		die("ibv_post_recv(info)");

	struct rdma_conn_param cp = {.initiator_depth = 1, .responder_resources = 1};
	if (rdma_connect(ctx.id, &cp))
		die("rdma_connect");
	if (rdma_get_cm_event(ctx.ec, &ev))
		die("rdma_get_cm_event");
	rdma_ack_cm_event(ev);
	printf("client: connected\n");

	wait_completion(&ctx, "recv region info");
	uint64_t raddr = be64toh(info.addr);
	uint32_t rkey = ntohl(info.rkey);
	printf("client: got rkey=0x%x remote addr=0x%llx\n", rkey, (unsigned long long)raddr);

	/* The actual one-sided write. */
	snprintf(ctx.buf, BUF_SIZE, "written directly by the client, pid %d", (int)getpid());
	struct ibv_sge sge = {
	    .addr = (uintptr_t)ctx.buf,
	    .length = strlen(ctx.buf) + 1,
	    .lkey = ctx.mr->lkey,
	};
	struct ibv_send_wr wr = {
	    .wr_id = 5,
	    .sg_list = &sge,
	    .num_sge = 1,
	    .opcode = IBV_WR_RDMA_WRITE, /* <-- not IBV_WR_SEND */
	    .send_flags = IBV_SEND_SIGNALED,
	    .wr.rdma =
		{
		    /* <-- the remote target */
		    .remote_addr = raddr,
		    .rkey = rkey,
		},
	};
	struct ibv_send_wr *bad;
	if (ibv_post_send(ctx.id->qp, &wr, &bad))
		die("ibv_post_send(rdma_write)");
	wait_completion(&ctx, "rdma write");
	printf("client: wrote \"%s\" into the server's memory\n", ctx.buf);

	/*
	 * The write is complete, but the server has no way to know that:
	 * a one-sided operation generates no completion on the remote side.
	 * So we send an ordinary message purely as a doorbell.
	 *
	 * The RDMA WRITE is ordered ahead of this SEND on the same queue
	 * pair, so by the time the server sees the doorbell its memory is
	 * already updated. That ordering guarantee is what makes
	 * write-then-notify a safe pattern.
	 */
	{
		static char    doorbell[16] = "done";
		struct ibv_mr *db_mr =
		    ibv_reg_mr(ctx.pd, doorbell, sizeof(doorbell), IBV_ACCESS_LOCAL_WRITE);
		if (!db_mr)
			die("ibv_reg_mr(doorbell)");
		struct ibv_sge sge = {
		    .addr = (uintptr_t)doorbell,
		    .length = sizeof(doorbell),
		    .lkey = db_mr->lkey,
		};
		struct ibv_send_wr wr = {
		    .wr_id = 6,
		    .sg_list = &sge,
		    .num_sge = 1,
		    .opcode = IBV_WR_SEND,
		    .send_flags = IBV_SEND_SIGNALED,
		};
		struct ibv_send_wr *bad;
		if (ibv_post_send(ctx.id->qp, &wr, &bad))
			die("ibv_post_send(doorbell)");
	}
	wait_completion(&ctx, "send done-notification");
	printf("client: notified server (a WRITE alone is silent)\n");

	rdma_disconnect(ctx.id);
}

int main(int argc, char **argv)
{
	const char *host = NULL, *port = "18515";
	int	    opt, listen_mode = 0;

	while ((opt = getopt(argc, argv, "ls:p:")) != -1) {
		switch (opt) {
		case 'l':
			listen_mode = 1;
			break;
		case 's':
			host = optarg;
			break;
		case 'p':
			port = optarg;
			break;
		default:
			fprintf(stderr, "usage: %s -l | -s host [-p port]\n", argv[0]);
			return 1;
		}
	}

	if (listen_mode)
		run_server(port);
	else if (host)
		run_client(host, port);
	else {
		fprintf(stderr, "specify -l (server) or -s host (client)\n");
		return 1;
	}
	return 0;
}
