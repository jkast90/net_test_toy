// Command rdma-lab drives the SoftRoCE lab from the command line.
//
// It calls the lab package in-process rather than talking to the agent over
// HTTP, so it works whether or not the agent is running. Like the agent, it
// expects to run inside the Lima VM as root: reading rxe link state and
// applying tc qdiscs both need privilege.
//
//	rdma-lab fabric
//	rdma-lab bench -mode write -duration 10
//	rdma-lab impair loss 1
//	rdma-lab counters -deltas
package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"os"
	"os/signal"
	"syscall"

	"github.com/jeremykast/rdma-lab/api/internal/cli"
	"github.com/jeremykast/rdma-lab/api/internal/lab"
)

func main() {
	cfg := lab.DefaultConfig()
	var (
		jsonOut = flag.Bool("json", false, "emit JSON instead of tables")
		noWait  = flag.Bool("no-wait", false, "skip settling delays (for tests)")
		sysfs   = flag.String("sysfs", "", "override the /sys root (for tests)")
	)
	flag.IntVar(&cfg.EndpointCount, "endpoints", cfg.EndpointCount, "number of lab endpoints")
	flag.StringVar(&cfg.Subnet, "subnet", cfg.Subnet, "endpoint subnet prefix")
	flag.StringVar(&cfg.Bridge, "bridge", cfg.Bridge, "bridge name")
	flag.Usage = func() { cli.Usage(os.Stderr) }
	flag.Parse()

	env := &cli.Env{
		Col: &lab.Collector{
			Runner:    lab.ExecRunner{},
			Cfg:       cfg,
			SysfsRoot: *sysfs,
			NoSettle:  *noWait,
		},
		Out:    os.Stdout,
		Err:    os.Stderr,
		JSON:   *jsonOut,
		NoWait: *noWait,
	}

	// Ctrl-C cancels the context, so a long benchmark stops promptly and
	// still runs its cleanup rather than leaving perftest servers behind.
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	if err := cli.Run(ctx, env, flag.Args()); err != nil {
		fmt.Fprintf(os.Stderr, "rdma-lab: %v\n", err)
		// Distinguish "you typed it wrong" from "the lab is broken", so
		// scripts can tell a bug from a failed measurement.
		if errors.Is(err, cli.ErrUsage) {
			os.Exit(2)
		}
		os.Exit(1)
	}
}
