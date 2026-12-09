/*
 * rdma_pingpong.c — a minimal RDMA RC send/recv example, using librdmacm
 * for connection setup and libibverbs for the data path.
 *
 *   server:  ./rdma_pingpong -l 18515
 *   client:  ./rdma_pingpong -s 10.55.0.1 -p 18515
 *
 * Build:  gcc -O2 -Wall -o rdma_pingpong rdma_pingpong.c -lrdmacm -libverbs
 *
 * The point of this file is to show the *shape* of a verbs program:
 *
 *   1. Get a connection identifier and resolve it to a device.
 *   2. Allocate a protection domain (PD) — the permission boundary that
 *      ties together memory regions and queue pairs.
 *   3. Register memory (MR). This pins the pages and hands the NIC the
 *      keys it needs. This is the step with no sockets equivalent, and
 *      it is why RDMA can DMA straight into your buffer.
 *   4. Create a completion queue (CQ) and a queue pair (QP).
 *   5. Post receives BEFORE connecting — an RC receive must already be
 *      waiting or the incoming send has nowhere to land.
 *   6. Exchange, then poll the CQ for completions.
 *
 * Note the asymmetry: posting work is cheap and lock-free, but you must
 * poll for completions yourself. Nothing wakes you up by default.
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

#define MSG_SIZE 4096
#define RX_DEPTH 16

static void die(const char *what)
{
	fprintf(stderr, "error: %s failed: %s\n", what, strerror(errno));
	exit(1);
}

struct context {
	struct rdma_event_channel *ec;
	struct rdma_cm_id	  *id;	/* connection identifier      */
	struct ibv_pd		  *pd;	/* protection domain          */
	struct ibv_cq		  *cq;	/* completion queue           */
	struct ibv_mr		  *mr;	/* registered memory region   */
	char			  *buf; /* the actual data buffer     */
};

/*
 * Allocate the verbs resources that hang off a connection: PD, CQ, the
 * data buffer, its memory registration, and the QP itself.
 */
static void setup_resources(struct context *ctx)
{
	ctx->pd = ibv_alloc_pd(ctx->id->verbs);
	if (!ctx->pd)
		die("ibv_alloc_pd");

	/* One CQ shared by both send and receive queues, for simplicity. */
	ctx->cq = ibv_create_cq(ctx->id->verbs, RX_DEPTH * 2, NULL, NULL, 0);
	if (!ctx->cq)
		die("ibv_create_cq");

	ctx->buf = calloc(1, MSG_SIZE);
	if (!ctx->buf)
		die("calloc");

	/*
	 * Register the buffer. LOCAL_WRITE is required for anything the
	 * device writes into (i.e. receive buffers). If you later want the
	 * peer to RDMA-read or RDMA-write this region directly, add
	 * IBV_ACCESS_REMOTE_READ / IBV_ACCESS_REMOTE_WRITE and send the
	 * rkey across — that is the step that turns this into true
	 * one-sided RDMA rather than two-sided send/recv.
	 */
	ctx->mr = ibv_reg_mr(ctx->pd, ctx->buf, MSG_SIZE, IBV_ACCESS_LOCAL_WRITE);
	if (!ctx->mr)
		die("ibv_reg_mr");

	struct ibv_qp_init_attr qp_attr = {
	    .send_cq = ctx->cq,
	    .recv_cq = ctx->cq,
	    .qp_type = IBV_QPT_RC, /* reliable connected */
	    .cap =
		{
		    .max_send_wr = RX_DEPTH,
		    .max_recv_wr = RX_DEPTH,
		    .max_send_sge = 1,
		    .max_recv_sge = 1,
		},
	};

	/* rdma_create_qp ties the QP to the cm_id, so rdma_connect/accept
	 * can drive the state transitions (INIT->RTR->RTS) for us. Doing
	 * that by hand with ibv_modify_qp is the "hard mode" version. */
	if (rdma_create_qp(ctx->id, ctx->pd, &qp_attr))
		die("rdma_create_qp");
}

/* Hand a receive buffer to the NIC. Must happen before data arrives. */
static void post_recv(struct context *ctx)
{
	struct ibv_sge sge = {
	    .addr = (uintptr_t)ctx->buf,
	    .length = MSG_SIZE,
	    .lkey = ctx->mr->lkey, /* local key from registration */
	};
	struct ibv_recv_wr wr = {
	    .wr_id = 1,
	    .sg_list = &sge,
	    .num_sge = 1,
	};
	struct ibv_recv_wr *bad = NULL;

	if (ibv_post_recv(ctx->id->qp, &wr, &bad))
		die("ibv_post_recv");
}

static void post_send(struct context *ctx, const char *msg)
{
	strncpy(ctx->buf, msg, MSG_SIZE - 1);

	struct ibv_sge sge = {
	    .addr = (uintptr_t)ctx->buf,
	    .length = strlen(ctx->buf) + 1,
	    .lkey = ctx->mr->lkey,
	};
	struct ibv_send_wr wr = {
	    .wr_id = 2,
	    .sg_list = &sge,
	    .num_sge = 1,
	    .opcode = IBV_WR_SEND,
	    .send_flags = IBV_SEND_SIGNALED, /* generate a completion */
	};
	struct ibv_send_wr *bad = NULL;

	if (ibv_post_send(ctx->id->qp, &wr, &bad))
		die("ibv_post_send");
}

/* Busy-poll the CQ until one completion shows up. */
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
		fprintf(stderr, "error: %s completed with status %s (%d)\n", what,
			ibv_wc_status_str(wc.status), wc.status);
		exit(1);
	}
}

static void run_server(const char *port)
{
	struct context	      ctx = {0};
	struct rdma_cm_event *event;
	struct rdma_cm_id    *listener;
	struct addrinfo	      hints = {.ai_flags = AI_PASSIVE}, *res;

	ctx.ec = rdma_create_event_channel();
	if (!ctx.ec)
		die("rdma_create_event_channel");
	if (rdma_create_id(ctx.ec, &listener, NULL, RDMA_PS_TCP))
		die("rdma_create_id");

	if (getaddrinfo(NULL, port, &hints, &res))
		die("getaddrinfo");
	if (rdma_bind_addr(listener, res->ai_addr))
		die("rdma_bind_addr");
	freeaddrinfo(res);

	if (rdma_listen(listener, 1))
		die("rdma_listen");
	printf("server: listening on port %s\n", port);

	/* CONNECT_REQUEST carries a new cm_id for the accepted connection. */
	if (rdma_get_cm_event(ctx.ec, &event))
		die("rdma_get_cm_event");
	if (event->event != RDMA_CM_EVENT_CONNECT_REQUEST) {
		fprintf(stderr, "error: unexpected event %s\n", rdma_event_str(event->event));
		exit(1);
	}
	ctx.id = event->id;
	rdma_ack_cm_event(event);

	setup_resources(&ctx);
	post_recv(&ctx); /* ready a buffer before accepting */

	struct rdma_conn_param cp = {.initiator_depth = 1, .responder_resources = 1};
	if (rdma_accept(ctx.id, &cp))
		die("rdma_accept");

	if (rdma_get_cm_event(ctx.ec, &event))
		die("rdma_get_cm_event");
	rdma_ack_cm_event(event);
	printf("server: connected\n");

	wait_completion(&ctx, "recv");
	printf("server: received \"%s\"\n", ctx.buf);

	post_send(&ctx, "pong");
	wait_completion(&ctx, "send");
	printf("server: sent \"pong\"\n");

	rdma_disconnect(ctx.id);
}

static void run_client(const char *host, const char *port)
{
	struct context	      ctx = {0};
	struct rdma_cm_event *event;
	struct addrinfo	     *res;

	ctx.ec = rdma_create_event_channel();
	if (!ctx.ec)
		die("rdma_create_event_channel");
	if (rdma_create_id(ctx.ec, &ctx.id, NULL, RDMA_PS_TCP))
		die("rdma_create_id");

	if (getaddrinfo(host, port, NULL, &res))
		die("getaddrinfo");

	/* Address resolution finds the local device that can reach the
	 * peer; route resolution figures out the path to it. Both are
	 * asynchronous, hence the event pumping. */
	if (rdma_resolve_addr(ctx.id, NULL, res->ai_addr, 2000))
		die("rdma_resolve_addr");
	freeaddrinfo(res);

	if (rdma_get_cm_event(ctx.ec, &event))
		die("rdma_get_cm_event");
	rdma_ack_cm_event(event);

	if (rdma_resolve_route(ctx.id, 2000))
		die("rdma_resolve_route");
	if (rdma_get_cm_event(ctx.ec, &event))
		die("rdma_get_cm_event");
	rdma_ack_cm_event(event);

	setup_resources(&ctx);
	post_recv(&ctx); /* for the reply, before we connect */

	struct rdma_conn_param cp = {.initiator_depth = 1, .responder_resources = 1};
	if (rdma_connect(ctx.id, &cp))
		die("rdma_connect");
	if (rdma_get_cm_event(ctx.ec, &event))
		die("rdma_get_cm_event");
	rdma_ack_cm_event(event);
	printf("client: connected\n");

	post_send(&ctx, "ping");
	wait_completion(&ctx, "send");
	printf("client: sent \"ping\"\n");

	wait_completion(&ctx, "recv");
	printf("client: received \"%s\"\n", ctx.buf);

	rdma_disconnect(ctx.id);
}

int main(int argc, char **argv)
{
	const char *host = NULL, *port = "18515";
	int	    opt, listen_mode = 0;

	while ((opt = getopt(argc, argv, "ls:p:h")) != -1) {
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
			fprintf(stderr,
				"usage: %s -l [-p port]          (server)\n"
				"       %s -s host [-p port]     (client)\n",
				argv[0], argv[0]);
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
