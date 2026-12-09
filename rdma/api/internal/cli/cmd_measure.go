package cli

import (
	"context"
	"fmt"
	"strings"

	"github.com/jeremykast/rdma-lab/api/internal/lab"
)

// ── bench ───────────────────────────────────────────────────────────────────

var cmdBench = &Command{
	Name:  "bench",
	Brief: "run one benchmark between two endpoints",
	Usage: "bench [-mode send|write|read|send-lat|write-lat|read-lat|atomic] [-server ep] [-client ep] [-duration s] [-size bytes]",
	Long: `The one-sided modes are the interesting ones. In write and read the
receiving side posts no work request at all: its CPU never sees the
transfer, and the operation completes without any software running on that
side. That is what actually distinguishes RDMA from a fast network stack.

The -lat modes report microseconds rather than Gb/s.`,
	Run: runBench,
}

func runBench(ctx context.Context, env *Env, c *Command, args []string) error {
	fs := flagSet(c)
	mode := fs.String("mode", "send", "benchmark mode")
	server := fs.String("server", "", "server endpoint (default: first)")
	client := fs.String("client", "", "client endpoint (default: second)")
	dur := fs.Int("duration", 0, "seconds to run (0 = perftest default)")
	size := fs.Int("size", 0, "message size in bytes (0 = perftest default)")
	quiet := fs.Bool("quiet", false, "suppress the live output, print only the result")
	if err := parseFlags(fs, c, args); err != nil {
		return err
	}

	req := lab.BenchRequest{
		Mode:     lab.BenchMode(*mode),
		Server:   *server,
		Client:   *client,
		Duration: *dur,
		MsgSize:  *size,
	}
	if _, ok := req.Mode.Tool(); !ok {
		return usagef("unknown mode %q", *mode)
	}

	// Streaming the run matters: a -D 10 benchmark is silent for ten
	// seconds otherwise, which looks like a hang.
	var onLine func(string)
	if !*quiet && !env.JSON {
		onLine = func(l string) { fmt.Fprintln(env.Err, l) }
	}

	res, err := env.Col.Bench(ctx, req, onLine)
	if err != nil {
		return err
	}
	if env.JSON {
		return emit(env, res)
	}
	printBench(env, res)
	if res.Err != "" {
		return fmt.Errorf("benchmark failed: %s", res.Err)
	}
	return nil
}

func printBench(env *Env, r *lab.BenchResult) {
	fmt.Fprintf(env.Out, "\n%s: %s -> %s (%s)\n", r.Mode, r.Client, r.Server, r.Tool)
	tw := table(env)
	if r.MsgBytes > 0 {
		fmt.Fprintf(tw, "  message size\t%d bytes\n", r.MsgBytes)
	}
	if r.Iterations > 0 {
		fmt.Fprintf(tw, "  iterations\t%d\n", r.Iterations)
	}
	if r.Mode.IsLatency() {
		fmt.Fprintf(tw, "  latency min\t%.2f us\n", r.LatMinUs)
		fmt.Fprintf(tw, "  latency typical\t%.2f us\n", r.LatTypicalUs)
		fmt.Fprintf(tw, "  latency max\t%.2f us\n", r.LatMaxUs)
		if r.LatP99Us > 0 {
			fmt.Fprintf(tw, "  latency p99\t%.2f us\n", r.LatP99Us)
		}
	} else {
		fmt.Fprintf(tw, "  bandwidth avg\t%.2f Gb/s\n", r.BWAvgGbps)
		fmt.Fprintf(tw, "  bandwidth peak\t%.2f Gb/s\n", r.BWPeakGbps)
		if r.MsgRateMpps > 0 {
			fmt.Fprintf(tw, "  message rate\t%.2f Mpps\n", r.MsgRateMpps)
		}
	}
	fmt.Fprintf(tw, "  elapsed\t%.1fs\n", float64(r.DurationMs)/1000)
	tw.Flush()
	if r.Err != "" {
		fmt.Fprintf(env.Out, "  error: %s\n", r.Err)
	}
}

// ── incast ──────────────────────────────────────────────────────────────────

var cmdIncast = &Command{
	Name:  "incast",
	Brief: "run every other endpoint against one receiver at once",
	Usage: "incast [-receiver ep] [-duration s]",
	Long: `Incast is the pattern that breaks real fabrics: many senders converge on
one receiver and the last-hop buffer fills.

Watch the per-sender split rather than the total. Real RoCE answers this
with PFC and DCQCN; SoftRoCE has neither, so what shows up here is the shape
of the problem — an aggregate divided unevenly — and not a faithful model of
how hardware would behave.`,
	Run: runIncast,
}

func runIncast(ctx context.Context, env *Env, c *Command, args []string) error {
	fs := flagSet(c)
	recv := fs.String("receiver", "", "receiving endpoint (default: first)")
	dur := fs.Int("duration", 10, "seconds to run")
	if err := parseFlags(fs, c, args); err != nil {
		return err
	}

	var onLine func(string)
	if !env.JSON {
		onLine = func(l string) { fmt.Fprintln(env.Err, l) }
	}

	res, err := env.Col.Incast(ctx, lab.IncastRequest{Receiver: *recv, Duration: *dur}, onLine)
	if err != nil {
		return err
	}
	if env.JSON {
		return emit(env, res)
	}

	fmt.Fprintf(env.Out, "\nincast -> %s over %ds\n\n", res.Receiver, res.Duration)
	tw := table(env)
	fmt.Fprintln(tw, "SENDER\tGb/s\tMpps\tSHARE")
	for _, s := range res.Senders {
		share := "-"
		if res.TotalGbps > 0 {
			share = fmt.Sprintf("%.0f%%", 100*s.BWGbps/res.TotalGbps)
		}
		fmt.Fprintf(tw, "%s\t%.2f\t%.2f\t%s\n", s.Name, s.BWGbps, s.MsgRateMpps, share)
	}
	fmt.Fprintf(tw, "TOTAL\t%.2f\t\t\n", res.TotalGbps)
	tw.Flush()

	for _, s := range res.Senders {
		if s.Err != "" {
			fmt.Fprintf(env.Out, "\n%s: %s\n", s.Name, s.Err)
		}
	}
	return nil
}

// ── tune ────────────────────────────────────────────────────────────────────

var cmdTune = &Command{
	Name:  "tune",
	Brief: "sweep a tuning knob and show the curve",
	Usage: "tune [-knob qp|size|depth|inline|all] [-mode send|write|read] [-server ep] [-client ep] [-duration s]",
	Long: `Each knob has a visible knee, and the knee is the lesson:

  qp      one queue pair cannot saturate a fast link — completion
          processing serialises. This is why NCCL and storage targets open
          several per peer.
  size    where a workload stops being overhead-bound and starts being
          bandwidth-bound. Decides whether batching is worth it.
  depth   too shallow a transmit queue and the pipeline drains between
          completions. The knee is roughly the bandwidth-delay product.
  inline  the payload is written into the work request, skipping a DMA
          read. Helps small messages only, so this sweep pins a small -s.

A sweep is one benchmark per point, so it takes knob-count x duration.`,
	Run: runTune,
}

func runTune(ctx context.Context, env *Env, c *Command, args []string) error {
	fs := flagSet(c)
	knob := fs.String("knob", "qp", "knob to sweep, or 'all'")
	mode := fs.String("mode", "send", "bandwidth mode")
	server := fs.String("server", "", "server endpoint (default: first)")
	client := fs.String("client", "", "client endpoint (default: second)")
	dur := fs.Int("duration", 5, "seconds per point")
	if err := parseFlags(fs, c, args); err != nil {
		return err
	}

	knobs := []lab.TuneKnob{lab.TuneKnob(*knob)}
	if *knob == "all" {
		knobs = []lab.TuneKnob{lab.KnobQP, lab.KnobSize, lab.KnobDepth, lab.KnobInline}
	} else if _, ok := lab.TuneKnobs()[*knob]; !ok {
		return usagef("unknown knob %q (want qp, size, depth, inline or all)", *knob)
	}

	var results []*lab.SweepResult
	for _, k := range knobs {
		req := lab.TuneRequest{
			Knob: k, Mode: lab.BenchMode(*mode),
			Server: *server, Client: *client, Duration: *dur,
		}

		var onPoint func(lab.SweepPoint)
		if !env.JSON {
			fmt.Fprintf(env.Err, "sweeping %s...\n", k)
			onPoint = func(p lab.SweepPoint) {
				if p.Err != "" {
					fmt.Fprintf(env.Err, "  %d: failed\n", p.Value)
					return
				}
				fmt.Fprintf(env.Err, "  %d: %.2f Gb/s\n", p.Value, p.GbPerSec)
			}
		}

		res, err := env.Col.Tune(ctx, req, onPoint)
		if err != nil {
			return err
		}
		results = append(results, res)
	}

	if env.JSON {
		if len(results) == 1 {
			return emit(env, results[0])
		}
		return emit(env, results)
	}
	for _, r := range results {
		printSweep(env, r)
	}
	return nil
}

// printSweep draws the curve as a bar chart. The shape is the whole point,
// and a column of numbers hides it.
func printSweep(env *Env, r *lab.SweepResult) {
	fmt.Fprintf(env.Out, "\n%s sweep (%s), %s -> %s\n\n", r.Knob, r.Flag, r.Client, r.Server)

	var max float64
	for _, p := range r.Points {
		if p.GbPerSec > max {
			max = p.GbPerSec
		}
	}

	tw := table(env)
	fmt.Fprintf(tw, "%s\tGb/s\t\n", strings.ToUpper(string(r.Knob)))
	for _, p := range r.Points {
		if p.Err != "" {
			fmt.Fprintf(tw, "%d\t-\t(failed)\n", p.Value)
			continue
		}
		fmt.Fprintf(tw, "%d\t%.2f\t%s\n", p.Value, p.GbPerSec, bar(p.GbPerSec, max, 40))
	}
	tw.Flush()
}

// bar renders v as a proportion of max, in width columns.
func bar(v, max float64, width int) string {
	if max <= 0 || v <= 0 {
		return ""
	}
	n := int(v / max * float64(width))
	if n < 1 {
		n = 1
	}
	return strings.Repeat("#", n)
}
