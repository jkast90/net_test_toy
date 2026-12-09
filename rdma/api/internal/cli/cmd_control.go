package cli

import (
	"context"
	"fmt"

	"github.com/jeremykast/rdma-lab/api/internal/lab"
)

// ── load ────────────────────────────────────────────────────────────────────

var cmdLoad = &Command{
	Name:  "load",
	Brief: "start, stop or inspect continuous background traffic",
	Usage: "load start|stop|status [-topology pairwise|incast] [-mode send|write|read] [-size bytes]",
	Long: `Benchmarks are one-shot: run, read a number, done. Impairment applied
while traffic is already in flight is the more realistic case, and the more
interesting one — start load, inject 1% loss, then watch "counters -deltas"
climb while throughput falls.

  pairwise  a<->b, c<->d, ... every endpoint busy, flows independent.
  incast    every endpoint sends to the first one.

Throughput per flow is estimated from packet counter deltas (sent_pkts for
SEND/WRITE, rcvd_pkts for READ) rather than from perftest: ib_send_bw -D N prints its summary only when it finishes, so
a long-running flow would otherwise report nothing until it ended.`,
	Run: runLoad,
}

func runLoad(ctx context.Context, env *Env, c *Command, args []string) error {
	if len(args) == 0 {
		return usagef("load needs a subcommand: start, stop or status")
	}
	action, rest := args[0], args[1:]

	fs := flagSet(c)
	topo := fs.String("topology", "pairwise", "pairwise or incast")
	mode := fs.String("mode", "send", "send, write or read")
	size := fs.Int("size", 0, "message size in bytes (0 = perftest default)")
	if err := parseFlags(fs, c, rest); err != nil {
		return err
	}

	switch action {
	case "start":
		st, err := env.Col.StartLoad(ctx, lab.LoadRequest{
			Topology: lab.LoadTopology(*topo),
			Mode:     lab.BenchMode(*mode),
			MsgSize:  *size,
		})
		if err != nil {
			return err
		}
		if env.JSON {
			return emit(env, st)
		}
		fmt.Fprintf(env.Out, "load started: %s, %s, %d flows\n", st.Topology, st.Mode, len(st.Flows))
		printFlows(env, st)
		return nil

	case "stop":
		st := env.Col.StopLoad(ctx)
		if st.Error != "" {
			return fmt.Errorf("load status: %s", st.Error)
		}
		if env.JSON {
			return emit(env, st)
		}
		fmt.Fprintln(env.Out, "load stopped")
		return nil

	case "status":
		st := env.Col.LoadStatus(ctx)
		if st.Error != "" {
			return fmt.Errorf("load status: %s", st.Error)
		}
		if env.JSON {
			return emit(env, st)
		}
		if !st.Running {
			fmt.Fprintln(env.Out, "no load running")
			return nil
		}
		fmt.Fprintf(env.Out, "load running: %s, %s, since %s\n", st.Topology, st.Mode, st.StartedAt)
		printFlows(env, st)
		return nil

	default:
		return usagef("unknown load subcommand %q (want start, stop or status)", action)
	}
}

func printFlows(env *Env, st *lab.LoadState) {
	if len(st.Flows) == 0 {
		return
	}
	tw := table(env)
	fmt.Fprintln(tw, "CLIENT\tSERVER\tPORT\tTOOL\tGb/s")
	for _, f := range st.Flows {
		fmt.Fprintf(tw, "%s\t%s\t%d\t%s\t%.2f\n", f.Client, f.Server, f.Port, f.Tool, f.GbPerSec)
	}
	tw.Flush()
}

// ── impair ──────────────────────────────────────────────────────────────────

var cmdImpair = &Command{
	Name:  "impair",
	Brief: "apply or clear network impairment on the endpoint links",
	Usage: "impair loss <pct> | delay <ms> [jitter] | reorder <pct> | rate <rate> | clear [-endpoint ep]",
	Long: `Impairment is what makes RDMA's failure mode visible. RC queue pairs
retransmit, but the retry count is bounded: past a few percent loss you do
not get gradual slowdown, you get completion status 12 (retry exceeded) and
a dead queue pair that the application must rebuild.

With no -endpoint, the impairment applies to every endpoint.

  impair loss 0.5          half a percent packet loss
  impair delay 10 2        10ms delay, 2ms jitter
  impair reorder 5         reorder 5% of packets
  impair rate 100mbit      cap the link
  impair clear             remove it`,
	Run: runImpair,
}

func runImpair(ctx context.Context, env *Env, c *Command, args []string) error {
	if len(args) == 0 {
		return usagef("impair needs a kind: loss, delay, reorder, rate or clear")
	}

	// The positional values come before the flags are parsed, so split them
	// off by hand: "impair loss 0.5 -endpoint rdma-a".
	kind := args[0]
	var positional []string
	rest := args[1:]
	for len(rest) > 0 && !isFlag(rest[0]) {
		positional = append(positional, rest[0])
		rest = rest[1:]
	}

	fs := flagSet(c)
	ep := fs.String("endpoint", "", "endpoint to impair (default: all)")
	if err := parseFlags(fs, c, rest); err != nil {
		return err
	}

	req := lab.ImpairRequest{Kind: kind, Endpoint: *ep}
	switch kind {
	case "loss":
		if len(positional) < 1 {
			return usagef("loss needs a percentage, e.g. impair loss 0.5")
		}
		v, err := parseFloat(positional[0])
		if err != nil {
			return usagef("loss: %v", err)
		}
		req.LossPct = v

	case "delay":
		if len(positional) < 1 {
			return usagef("delay needs milliseconds, e.g. impair delay 10")
		}
		v, err := parseFloat(positional[0])
		if err != nil {
			return usagef("delay: %v", err)
		}
		req.DelayMs = v
		if len(positional) > 1 {
			j, err := parseFloat(positional[1])
			if err != nil {
				return usagef("jitter: %v", err)
			}
			req.JitterMs = j
		}

	case "reorder":
		if len(positional) < 1 {
			return usagef("reorder needs a percentage, e.g. impair reorder 5")
		}
		v, err := parseFloat(positional[0])
		if err != nil {
			return usagef("reorder: %v", err)
		}
		req.ReorderPct = v

	case "rate":
		if len(positional) < 1 {
			return usagef("rate needs a rate, e.g. impair rate 100mbit")
		}
		req.Rate = positional[0]

	case "clear":
		// Nothing to parse.

	default:
		return usagef("unknown impairment kind %q", kind)
	}

	applied, err := env.Col.Impair(ctx, req)
	if err != nil {
		return err
	}
	if env.JSON {
		return emit(env, map[string]any{"kind": kind, "applied": applied})
	}
	if kind == "clear" {
		fmt.Fprintf(env.Out, "cleared impairment on %d endpoint(s): %v\n", len(applied), applied)
		return nil
	}
	fmt.Fprintf(env.Out, "applied %s to %d endpoint(s): %v\n", kind, len(applied), applied)
	return nil
}

func isFlag(s string) bool { return len(s) > 1 && s[0] == '-' }

// ── chaos ───────────────────────────────────────────────────────────────────

var cmdChaos = &Command{
	Name:  "chaos",
	Brief: "inject a deliberate failure, or list the available ones",
	Usage: "chaos [actions] | chaos <action> <endpoint>",
	Long: `Shows how RDMA connections die, which is genuinely unlike TCP.

  kill-device      deletes the rxe device out from under its queue pairs.
                   They tear down immediately.
  kill-container   stops the container without closing its queue pairs. The
                   surviving peer gets NO immediate error: it retries until
                   retry_exceeded_err trips, seconds later. That delay is
                   the point — it is why RDMA failure detection is slower
                   than a TCP reset.
  link-down        takes the veth down: both ends alive, path broken.
  link-up          brings it back. Queue pairs already in ERROR stay dead.
  restore          rebuilds the lab with rdma-lab-up.

Run "rdma-lab qp" afterwards to see the queue pair states.`,
	Run: runChaos,
}

func runChaos(ctx context.Context, env *Env, c *Command, args []string) error {
	if len(args) == 0 || args[0] == "actions" {
		acts := lab.ChaosActions()
		if env.JSON {
			return emit(env, acts)
		}
		tw := table(env)
		for _, name := range sortedKeys(acts) {
			fmt.Fprintf(tw, "%s\t%s\n", name, acts[name])
		}
		return tw.Flush()
	}

	action := args[0]
	endpoint := ""
	if len(args) > 1 {
		endpoint = args[1]
	}
	if len(args) > 2 {
		return usagef("chaos takes at most an action and an endpoint")
	}
	if endpoint == "" && action != "restore" {
		return usagef("%s needs an endpoint", action)
	}

	res, err := env.Col.Chaos(ctx, lab.ChaosRequest{Action: action, Endpoint: endpoint})
	if err != nil {
		return err
	}
	if env.JSON {
		return emit(env, res)
	}
	fmt.Fprintf(env.Out, "%s: applied to %s\n\n%s\n", res.Action, res.Endpoint, res.Message)
	if !res.Recoverable {
		fmt.Fprintf(env.Out, "\nThis is not undone by an inverse action: run 'rdma-lab chaos restore'.\n")
	}
	return nil
}
