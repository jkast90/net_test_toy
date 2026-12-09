// Package cli implements the rdma-lab command-line interface.
//
// The CLI calls the lab package in-process rather than talking to the agent
// over HTTP. It runs inside the VM, where the rxe devices and containers
// live, so going through the network would add a hop without adding
// anything — and it keeps the CLI usable when the agent is not running.
//
// Everything here is written against io.Writer and lab.Runner rather than
// os.Stdout and exec, so a test can drive a whole command with recorded
// command output and assert on what it printed.
package cli

import (
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"sort"
	"strconv"
	"strings"
	"text/tabwriter"
	"time"

	"github.com/jeremykast/rdma-lab/api/internal/lab"
)

// ErrUsage signals that the user asked for something malformed. main turns
// it into exit status 2, keeping "you typed it wrong" distinct from "the
// lab is broken", which is exit 1.
var ErrUsage = errors.New("usage")

// usagef builds an ErrUsage-wrapped error, so callers can just return it.
func usagef(format string, args ...any) error {
	return fmt.Errorf("%w: "+format, append([]any{ErrUsage}, args...)...)
}

// Env is everything a command needs from the outside world. Passing it
// explicitly rather than reaching for globals is what makes the commands
// testable: a test supplies a fake Runner and a bytes.Buffer.
type Env struct {
	Col    *lab.Collector
	Out    io.Writer
	Err    io.Writer
	JSON   bool // -json: emit machine-readable output instead of a table
	NoWait bool // -no-wait: skip the sleeps that only matter against real hardware
}

// Command is one subcommand.
type Command struct {
	Name  string
	Brief string // one line, for the command list
	Usage string // argument syntax, shown on error and in help
	Long  string // optional paragraph explaining what the output means

	// Run receives the command itself alongside the arguments after the
	// subcommand name. Passing the command in breaks the initialization
	// cycle that would otherwise form: the var holds the func, and the
	// func needs the var's Usage string for its error messages.
	Run func(ctx context.Context, env *Env, c *Command, args []string) error
}

// Commands returns every subcommand, in the order help lists them. The
// order is deliberate: inspect first, then measure, then break things.
func Commands() []*Command {
	return []*Command{
		cmdFabric,
		cmdEndpoints,
		cmdCounters,
		cmdQP,
		cmdBench,
		cmdIncast,
		cmdTune,
		cmdLoad,
		cmdImpair,
		cmdChaos,
		cmdConfig,
	}
}

// Lookup finds a command by name.
func Lookup(name string) (*Command, bool) {
	for _, c := range Commands() {
		if c.Name == name {
			return c, true
		}
	}
	return nil, false
}

// Usage writes the top-level help.
func Usage(w io.Writer) {
	fmt.Fprint(w, `rdma-lab — inspect and exercise the SoftRoCE lab

Usage:
  rdma-lab [-json] <command> [arguments]

Commands:
`)
	tw := tabwriter.NewWriter(w, 0, 0, 2, ' ', 0)
	for _, c := range Commands() {
		fmt.Fprintf(tw, "  %s\t%s\n", c.Name, c.Brief)
	}
	tw.Flush()
	fmt.Fprint(w, `
Global flags:
  -json        emit JSON instead of tables, for scripting
  -endpoints   number of lab endpoints (default 4)
  -no-wait     skip settling delays; for tests, not for real runs

Run "rdma-lab help <command>" for detail on one command.
`)
}

// Help writes the help for one command.
func Help(w io.Writer, c *Command) {
	fmt.Fprintf(w, "usage: rdma-lab %s\n\n%s\n", c.Usage, c.Brief)
	if c.Long != "" {
		fmt.Fprintf(w, "\n%s\n", strings.TrimSpace(c.Long))
	}
}

// ── shared output helpers ───────────────────────────────────────────────────

// emit writes v as indented JSON. Every command routes its -json output
// through here so the shape is consistent.
func emit(env *Env, v any) error {
	enc := json.NewEncoder(env.Out)
	enc.SetIndent("", "  ")
	return enc.Encode(v)
}

// table builds an aligned table on env.Out.
func table(env *Env) *tabwriter.Writer {
	return tabwriter.NewWriter(env.Out, 0, 0, 2, ' ', 0)
}

// yesNo renders a bool as a short, scannable word rather than true/false.
func yesNo(b bool) string {
	if b {
		return "yes"
	}
	return "no"
}

// healthMark pairs the health word with a symbol, so a wide table can be
// skimmed down one column.
func healthMark(h lab.Health) string {
	switch h {
	case lab.HealthUp:
		return "+ up"
	case lab.HealthDegraded:
		return "! degraded"
	case lab.HealthDown:
		return "x down"
	default:
		return string(h)
	}
}

// flagSet builds a FlagSet that reports errors through our own usage path
// rather than printing to stderr and exiting.
func flagSet(c *Command) *flag.FlagSet {
	fs := flag.NewFlagSet(c.Name, flag.ContinueOnError)
	fs.SetOutput(io.Discard)
	fs.Usage = func() {}
	return fs
}

// parseFlags parses and converts any error into an ErrUsage.
func parseFlags(fs *flag.FlagSet, c *Command, args []string) error {
	if err := fs.Parse(args); err != nil {
		return usagef("%v\nusage: rdma-lab %s", err, c.Usage)
	}
	return nil
}

// sortedKeys gives map output a stable order, so -json diffs and table rows
// do not shuffle between runs.
func sortedKeys[V any](m map[string]V) []string {
	out := make([]string, 0, len(m))
	for k := range m {
		out = append(out, k)
	}
	sort.Strings(out)
	return out
}

// sleepCtx waits n seconds, returning early if the context is cancelled.
// The lab package has an unexported equivalent; duplicating it here keeps
// the CLI from widening that package's API for one helper.
func sleepCtx(ctx context.Context, n int) {
	t := time.NewTimer(time.Duration(n) * time.Second)
	defer t.Stop()
	select {
	case <-t.C:
	case <-ctx.Done():
	}
}

// parseFloat parses a positional numeric argument, with an error message
// naming what was actually given rather than echoing strconv's.
func parseFloat(s string) (float64, error) {
	v, err := strconv.ParseFloat(s, 64)
	if err != nil {
		return 0, fmt.Errorf("%q is not a number", s)
	}
	return v, nil
}

// Run dispatches one invocation. It returns the error rather than exiting,
// so tests can drive it directly.
func Run(ctx context.Context, env *Env, args []string) error {
	if len(args) == 0 {
		Usage(env.Out)
		return nil
	}

	name := args[0]
	if name == "help" || name == "-h" || name == "--help" {
		if len(args) > 1 {
			c, ok := Lookup(args[1])
			if !ok {
				return usagef("unknown command %q", args[1])
			}
			Help(env.Out, c)
			return nil
		}
		Usage(env.Out)
		return nil
	}

	c, ok := Lookup(name)
	if !ok {
		return usagef("unknown command %q\n\nRun \"rdma-lab help\" for the command list.", name)
	}
	for _, arg := range args[1:] {
		if arg == "-h" || arg == "--help" {
			Help(env.Out, c)
			return nil
		}
	}
	if mutates(name, args[1:]) {
		cfg := env.Col.Cfg
		if _, err := env.Col.Runner.Run(ctx, "rdma-lab-guard", strconv.Itoa(cfg.EndpointCount), cfg.Bridge, cfg.Subnet); err != nil {
			return fmt.Errorf("RDMA ownership preflight: %w", err)
		}
	}
	return c.Run(ctx, env, c, args[1:])
}

func mutates(name string, args []string) bool {
	switch name {
	case "bench", "incast", "tune", "impair":
		return true
	case "load":
		return len(args) > 0 && args[0] != "status"
	case "chaos":
		return len(args) > 0 && args[0] != "actions"
	}
	return false
}
