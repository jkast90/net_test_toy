package cli

import (
	"context"
	"fmt"

	"github.com/jeremykast/rdma-lab/api/internal/lab"
)

// ── fabric ──────────────────────────────────────────────────────────────────

var cmdFabric = &Command{
	Name:  "fabric",
	Brief: "show the whole lab: bridge, endpoints, modules, sysctls",
	Usage: "fabric [-json]",
	Long: `Reads every source independently, so one broken piece does not hide the
rest: a lab with Docker stopped still shows its rxe links, and seeing which
half is broken is the point.

Warnings call out the preconditions RoCE-over-veth needs. accept_local=1 and
rp_filter=0 are not optional — without them the kernel drops every packet in
this lab, because each one has a source address that is also local.`,
	Run: runFabric,
}

func runFabric(ctx context.Context, env *Env, c *Command, args []string) error {
	fs := flagSet(c)
	if err := parseFlags(fs, c, args); err != nil {
		return err
	}
	f, err := env.Col.Fabric(ctx)
	if err != nil {
		return err
	}
	if env.JSON {
		return emit(env, f)
	}

	fmt.Fprintf(env.Out, "fabric %s  bridge %s (%s)  %s\n\n",
		healthMark(f.Health), f.Bridge, upDown(f.BridgeUp), f.Subnet)

	tw := table(env)
	fmt.Fprintln(tw, "ENDPOINT\tIP\tDEVICE\tLINK\tMTU\tCONTAINER\tIMPAIRMENT\tHEALTH")
	for _, e := range f.Endpoints {
		fmt.Fprintf(tw, "%s\t%s\t%s\t%s\t%d\t%s\t%s\t%s\n",
			e.Name, e.IP, e.RxeDev, linkWord(e), e.ActiveMTU,
			containerWord(e), impairWord(e.Impairment), healthMark(e.Health))
	}
	tw.Flush()

	if len(f.Modules) > 0 {
		fmt.Fprintln(env.Out)
		mt := table(env)
		fmt.Fprintln(mt, "MODULE\tLOADED\tREQUIRED")
		for _, m := range f.Modules {
			fmt.Fprintf(mt, "%s\t%s\t%s\n", m.Name, yesNo(m.Loaded), yesNo(m.Required))
		}
		mt.Flush()
	}

	// Only show sysctls that are wrong. A correct one is noise; a wrong one
	// explains why nothing works.
	var bad []lab.Sysctl
	for _, s := range f.Sysctls {
		if !s.OK {
			bad = append(bad, s)
		}
	}
	if len(bad) > 0 {
		fmt.Fprintf(env.Out, "\nsysctls needing attention:\n")
		st := table(env)
		fmt.Fprintln(st, "KEY\tVALUE\tEXPECTED")
		for _, s := range bad {
			fmt.Fprintf(st, "%s\t%s\t%s\n", s.Key, s.Value, s.Expected)
		}
		st.Flush()
	}

	for _, w := range f.Warnings {
		fmt.Fprintf(env.Out, "\nwarning: %s\n", w)
	}
	return nil
}

func upDown(b bool) string {
	if b {
		return "up"
	}
	return "down"
}

func linkWord(e lab.Endpoint) string {
	if e.LinkState == "" {
		return "-"
	}
	return e.LinkState
}

func containerWord(e lab.Endpoint) string {
	if e.ContainerRunning {
		return "running"
	}
	if e.ContainerStatus != "" {
		return e.ContainerStatus
	}
	return "-"
}

func impairWord(i *lab.Impairment) string {
	if i == nil {
		return "clean"
	}
	var parts []string
	if i.LossPct > 0 {
		parts = append(parts, fmt.Sprintf("loss %g%%", i.LossPct))
	}
	if i.DelayMs > 0 {
		d := fmt.Sprintf("delay %gms", i.DelayMs)
		if i.JitterMs > 0 {
			d += fmt.Sprintf("±%gms", i.JitterMs)
		}
		parts = append(parts, d)
	}
	if i.ReorderPct > 0 {
		parts = append(parts, fmt.Sprintf("reorder %g%%", i.ReorderPct))
	}
	if i.Rate != "" {
		parts = append(parts, "rate "+i.Rate)
	}
	if len(parts) == 0 {
		return i.Kind
	}
	return joinComma(parts)
}

func joinComma(parts []string) string {
	out := ""
	for i, p := range parts {
		if i > 0 {
			out += ", "
		}
		out += p
	}
	return out
}

// ── endpoints ───────────────────────────────────────────────────────────────

var cmdEndpoints = &Command{
	Name:  "endpoints",
	Brief: "list the endpoints the lab is configured to have",
	Usage: "endpoints [-json]",
	Long: `The list is generated from the endpoint count, exactly as the Ansible
playbook generates it, rather than discovered from the kernel. Anything the
kernel is missing relative to this list is therefore a fault, not a
difference of opinion about what the lab should contain.`,
	Run: runEndpoints,
}

func runEndpoints(ctx context.Context, env *Env, c *Command, args []string) error {
	fs := flagSet(c)
	if err := parseFlags(fs, c, args); err != nil {
		return err
	}
	eps := env.Col.Cfg.Expected()
	if env.JSON {
		return emit(env, eps)
	}
	tw := table(env)
	fmt.Fprintln(tw, "ENDPOINT\tIP\tVETH\tDEVICE")
	for _, e := range eps {
		fmt.Fprintf(tw, "%s\t%s\t%s\t%s\n", e.Name, e.IP, e.Veth, e.RxeDev)
	}
	return tw.Flush()
}

// ── config ──────────────────────────────────────────────────────────────────

var cmdConfig = &Command{
	Name:  "config",
	Brief: "show the lab configuration this CLI is using",
	Usage: "config [-json]",
	Long: `Mirrors the vars in ansible/rdma-host.yml. If these disagree with the
playbook, the CLI and the lab disagree about what exists — pass -endpoints
to match rdma_endpoint_count.`,
	Run: runConfig,
}

func runConfig(ctx context.Context, env *Env, c *Command, args []string) error {
	fs := flagSet(c)
	if err := parseFlags(fs, c, args); err != nil {
		return err
	}
	cfg := env.Col.Cfg
	if env.JSON {
		return emit(env, cfg)
	}
	tw := table(env)
	fmt.Fprintf(tw, "endpoints\t%d\n", cfg.EndpointCount)
	fmt.Fprintf(tw, "subnet\t%s.0/%d\n", cfg.Subnet, cfg.SubnetCIDR)
	fmt.Fprintf(tw, "bridge\t%s\n", cfg.Bridge)
	return tw.Flush()
}

// ── qp ──────────────────────────────────────────────────────────────────────

var cmdQP = &Command{
	Name:  "qp",
	Brief: "list queue pairs and their states",
	Usage: "qp [-json]",
	Long: `Queue pair state is how RDMA failure differs from TCP. A QP that
exhausts its retry count goes to ERR and stays there: every subsequent post
fails immediately, and the application must destroy and rebuild it. There is
no retransmit-and-carry-on.

States: RESET INIT RTR RTS (healthy, ready to send) ERR (dead).`,
	Run: runQP,
}

func runQP(ctx context.Context, env *Env, c *Command, args []string) error {
	fs := flagSet(c)
	if err := parseFlags(fs, c, args); err != nil {
		return err
	}
	qps := env.Col.QueuePairs(ctx)
	if env.JSON {
		// A nil slice marshals as null; an empty list is the truer answer.
		if qps == nil {
			qps = []lab.QueuePair{}
		}
		return emit(env, qps)
	}
	if len(qps) == 0 {
		fmt.Fprintln(env.Out, "no queue pairs")
		return nil
	}
	tw := table(env)
	fmt.Fprintln(tw, "DEVICE\tQPN\tTYPE\tSTATE\tPID\tPROCESS")
	for _, q := range qps {
		pid := "-"
		if q.PID != 0 {
			pid = fmt.Sprint(q.PID)
		}
		proc := q.Process
		if proc == "" {
			proc = "-"
		}
		fmt.Fprintf(tw, "%s\t%d\t%s\t%s\t%s\t%s\n",
			q.Device, q.QPN, q.Type, q.State, pid, proc)
	}
	return tw.Flush()
}
