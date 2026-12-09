package cli

import (
	"context"
	"fmt"

	"github.com/jeremykast/rdma-lab/api/internal/lab"
)

var cmdCounters = &Command{
	Name:  "counters",
	Brief: "read the RDMA hardware counters",
	Usage: "counters [-json] [-deltas] [-all] [endpoint]",
	Long: `These are the numbers real RDMA operators watch. They turn "throughput
dropped" into "here is the mechanism".

By default only counters that are nonzero are shown, plus every error
counter. -all shows the full set including zeros.

The counters worth knowing:

  retry_exceeded_err    the QP gave up after exhausting retries. This is the
                        loss cliff: the QP goes to ERROR and does not
                        recover. Must be 0 on a healthy fabric.
  rcvd_seq_err          a packet arrived out of sequence — loss or reordering.
  out_of_seq_request    the responder saw a gap in the sequence space.
  duplicate_request     the peer retransmitted something already received.
  rcvd_rnr_err          the receiver had no posted buffer. An application
  send_rnr_err          flow-control problem, not a network one.

Values are cumulative for the lifetime of the rxe device: they reset only
when the device is recreated. Use -deltas, which reports the change since
the previous invocation, to see what is moving now.`,
	Run: runCounters,
}

func runCounters(ctx context.Context, env *Env, c *Command, args []string) error {
	fs := flagSet(c)
	deltas := fs.Bool("deltas", false, "show change since the previous sample")
	all := fs.Bool("all", false, "include counters that are zero")
	reset := fs.Bool("reset", false, "drop the delta baseline and exit")
	explain := fs.Bool("explain", false, "describe what each counter means and exit")
	if err := parseFlags(fs, c, args); err != nil {
		return err
	}

	if *explain {
		meta := lab.CounterMetadata()
		if env.JSON {
			return emit(env, meta)
		}
		tw := table(env)
		fmt.Fprintln(tw, "COUNTER\tERROR?\tMEANING")
		for _, m := range meta {
			fmt.Fprintf(tw, "%s\t%s\t%s\n", m.Name, yesNo(m.IsError), m.Help)
		}
		return tw.Flush()
	}

	if *reset {
		env.Col.ResetCounters()
		fmt.Fprintln(env.Out, "counter baseline reset")
		return nil
	}

	rest := fs.Args()
	if len(rest) > 1 {
		return usagef("expected at most one endpoint, got %d", len(rest))
	}

	snap := env.Col.Counters(ctx)

	// -deltas needs two samples to have anything to compare. Taking the
	// second one here means a single invocation is useful, rather than
	// reporting nothing until the user runs it twice.
	if *deltas && snap.IntervalMs == 0 {
		if !env.NoWait {
			sleepCtx(ctx, 1)
		}
		snap = env.Col.Counters(ctx)
	}

	if len(rest) == 1 {
		filtered, err := filterDevices(snap, rest[0])
		if err != nil {
			return err
		}
		snap = filtered
	}

	if env.JSON {
		return emit(env, snap)
	}
	return printCounters(env, snap, *deltas, *all)
}

// filterDevices narrows a snapshot to one endpoint, by container name or
// device name — whichever the user happened to have in hand.
func filterDevices(snap *lab.CountersSnapshot, name string) (*lab.CountersSnapshot, error) {
	out := &lab.CountersSnapshot{CollectedAt: snap.CollectedAt, IntervalMs: snap.IntervalMs}
	for _, d := range snap.Devices {
		if d.Endpoint == name || d.Device == name {
			out.Devices = append(out.Devices, d)
		}
	}
	if len(out.Devices) == 0 {
		return nil, usagef("unknown endpoint %q", name)
	}
	return out, nil
}

func printCounters(env *Env, snap *lab.CountersSnapshot, deltas, all bool) error {
	if deltas {
		// Two samples taken back to back can land in the same millisecond,
		// so report the interval only when it is meaningful rather than
		// suppressing the header and leaving the numbers unlabelled.
		if snap.IntervalMs > 0 {
			fmt.Fprintf(env.Out, "deltas over %.1fs\n\n", float64(snap.IntervalMs)/1000)
		} else {
			fmt.Fprintf(env.Out, "deltas over <1ms\n\n")
		}
	}

	for _, d := range snap.Devices {
		if !d.Present {
			fmt.Fprintf(env.Out, "%s (%s): device missing\n\n", d.Endpoint, d.Device)
			continue
		}

		flag := ""
		if d.ErrorsMoved {
			flag = "  ** error counters moved **"
		}
		fmt.Fprintf(env.Out, "%s (%s)%s\n", d.Endpoint, d.Device, flag)

		src := d.Counters
		if deltas {
			// Nil deltas mean this is the first sample; saying so beats
			// printing a table of zeros that looks like a clean fabric.
			if d.Deltas == nil {
				fmt.Fprintf(env.Out, "  no previous sample to compare against\n\n")
				continue
			}
			src = d.Deltas
		}

		tw := table(env)
		shown := 0
		for _, name := range lab.CounterNames() {
			v, ok := src[name]
			if !ok {
				continue
			}
			if !all && v == 0 && !lab.IsErrorCounter(name) {
				continue
			}
			mark := ""
			if v > 0 && lab.IsErrorCounter(name) {
				mark = " *"
			}
			fmt.Fprintf(tw, "  %s\t%d%s\n", name, v, mark)
			shown++
		}
		tw.Flush()
		if shown == 0 {
			fmt.Fprintln(env.Out, "  (all zero)")
		}
		fmt.Fprintln(env.Out)
	}
	return nil
}
