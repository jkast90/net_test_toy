package lab

import (
	"bufio"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"os/exec"
	"regexp"
	"strconv"
	"strings"
	"time"
)

// Runner executes a command inside the VM. It exists so the collector can be
// tested against recorded output instead of a live kernel.
type Runner interface {
	Run(ctx context.Context, name string, args ...string) ([]byte, error)
}

// StreamRunner is a Runner that can deliver output line by line as it is
// produced, rather than only when the command exits. ExecRunner implements
// it; a Runner that does not is driven through Run instead, with every line
// delivered at once on completion.
//
// Benchmarks are the reason: `ib_send_bw -D 10` is silent for ten seconds,
// and a UI showing nothing for that long looks hung.
type StreamRunner interface {
	Runner
	Stream(ctx context.Context, onLine func(string), name string, args ...string) (string, error)
}

// ExecRunner runs commands for real. The agent runs as root inside the VM
// (see the systemd unit), so no sudo is needed here.
type ExecRunner struct{}

func (ExecRunner) Run(ctx context.Context, name string, args ...string) ([]byte, error) {
	cmd := exec.CommandContext(ctx, name, args...)
	out, err := cmd.Output()
	if err != nil {
		var ee *exec.ExitError
		if ok := asExitError(err, &ee); ok && len(ee.Stderr) > 0 {
			return out, fmt.Errorf("%s: %w: %s", name, err, strings.TrimSpace(string(ee.Stderr)))
		}
		return out, fmt.Errorf("%s: %w", name, err)
	}
	return out, nil
}

// Stream runs a command, forwarding each output line to onLine as it
// arrives, and returns the complete output.
func (ExecRunner) Stream(ctx context.Context, onLine func(string), name string, args ...string) (string, error) {
	cmd := exec.CommandContext(ctx, name, args...)
	stdout, err := cmd.StdoutPipe()
	if err != nil {
		return "", err
	}
	cmd.Stderr = cmd.Stdout.(io.Writer)
	if err := cmd.Start(); err != nil {
		return "", err
	}

	var sb strings.Builder
	sc := bufio.NewScanner(stdout)
	sc.Buffer(make([]byte, 0, 64*1024), 1024*1024)
	for sc.Scan() {
		line := sc.Text()
		sb.WriteString(line)
		sb.WriteByte('\n')
		if onLine != nil {
			onLine(line)
		}
	}
	err = cmd.Wait()
	return sb.String(), err
}

func asExitError(err error, target **exec.ExitError) bool {
	ee, ok := err.(*exec.ExitError)
	if ok {
		*target = ee
	}
	return ok
}

// Collector reads lab state. Topology (which endpoints exist, and their
// names/IPs) comes from the same generation rule Ansible uses, so the agent
// and the playbook cannot disagree about what the lab is supposed to be.
type Collector struct {
	Runner Runner
	Cfg    Config

	// SysfsRoot overrides the /sys mount point that hardware counters are
	// read from. Empty means DefaultSysfsRoot. Counters come from sysfs
	// directly rather than through Runner, so this is the seam that lets
	// them be read from a fixture tree instead of a live kernel.
	SysfsRoot string

	// NoSettle skips the fixed delays that let a perftest server bind
	// before its client connects, and let killed processes actually die.
	// Those waits are needed against real containers and pure cost against
	// a fake Runner, where a whole tuning sweep would otherwise spend a
	// minute asleep.
	NoSettle bool

	// baseline holds the previous hardware-counter sample, so Counters can
	// serve deltas without the client tracking state. See counters.go.
	baseline counterBaseline

	// ProcRoot overrides /proc, so CPU sampling can be tested against a
	// fake tree. See cpu.go.
	ProcRoot string

	// load tracks the continuous-traffic flows this agent started. See
	// load.go.
	load loadState
}

// Config mirrors the vars in ansible/rdma-host.yml. Endpoint identity is derived
// rather than listed, exactly as the playbook derives it.
type Config struct {
	EndpointCount int    `json:"endpointCount"`
	Subnet        string `json:"subnet"`     // 10.55.0
	SubnetCIDR    int    `json:"subnetCidr"` // 24
	Bridge        string `json:"bridge"`     // rdma-br0
}

func DefaultConfig() Config {
	return Config{EndpointCount: 4, Subnet: "10.55.0", SubnetCIDR: 24, Bridge: "rdma-br0"}
}

const letters = "abcdefghijklmnopqrstuvwxyz"

// Expected returns the endpoints the lab is configured to have, with no
// runtime state filled in. Anything the kernel is missing relative to this
// list is a fault the UI should show, which is why the list is generated
// from config rather than discovered.
func (c Config) Expected() []Endpoint {
	n := c.EndpointCount
	if n > len(letters) {
		n = len(letters)
	}
	eps := make([]Endpoint, 0, n)
	for i := 0; i < n; i++ {
		l := string(letters[i])
		eps = append(eps, Endpoint{
			Name:   "rdma-" + l,
			IP:     fmt.Sprintf("%s.%d", c.Subnet, i+1),
			Veth:   "rxe-veth-" + l,
			RxeDev: "rxe_" + l,
		})
	}
	return eps
}

// Fabric collects the full state of the lab.
//
// Each source is read independently and a failure in one does not abort the
// others: a lab with Docker stopped should still show its rxe links, since
// seeing which half is broken is the entire point of the view.
func (c *Collector) Fabric(ctx context.Context) (*Fabric, error) {
	if c.Cfg.EndpointCount == 0 {
		c.Cfg = DefaultConfig()
	}
	f := &Fabric{
		Bridge:      c.Cfg.Bridge,
		Subnet:      fmt.Sprintf("%s.0/%d", c.Cfg.Subnet, c.Cfg.SubnetCIDR),
		Endpoints:   c.Cfg.Expected(),
		CollectedAt: time.Now().UTC().Format(time.RFC3339),
	}

	links := c.rdmaLinks(ctx)
	addrs := c.netdevs(ctx)
	ctrs := c.containers(ctx)

	for i := range f.Endpoints {
		ep := &f.Endpoints[i]

		if l, ok := links[ep.RxeDev]; ok {
			ep.LinkState, ep.PhysicalState = l.State, l.PhysicalState
		}
		if a, ok := addrs[ep.Veth]; ok {
			ep.NetdevUP, ep.MTU = a.OperState == "UP", a.MTU
		}
		if s, ok := ctrs[ep.Name]; ok {
			ep.ContainerRunning, ep.ContainerStatus = s.State == "running", s.Status
		}
		ep.Impairment = c.impairment(ctx, ep.Veth)
		ep.PortState, ep.ActiveMTU = c.portInfo(ctx, ep)
		ep.Health = endpointHealth(ep)
	}

	f.Modules = c.modules(ctx)
	f.Sysctls = c.sysctls(ctx)
	f.BridgeUp = c.bridgeUp(ctx)
	f.Health, f.Warnings = fabricHealth(f)
	return f, nil
}

// endpointHealth rolls the per-source facts into one status. "degraded"
// means the endpoint exists but something about it is off (impaired link,
// link not ACTIVE); "down" means a piece is missing outright.
func endpointHealth(ep *Endpoint) Health {
	switch {
	case ep.LinkState == "", !ep.ContainerRunning, !ep.NetdevUP:
		return HealthDown
	case ep.LinkState != "ACTIVE", ep.PortState != "PORT_ACTIVE":
		return HealthDegraded
	case ep.Impairment != nil:
		return HealthDegraded
	}
	return HealthUp
}

func fabricHealth(f *Fabric) (Health, []string) {
	var warns []string
	worst := HealthUp

	if !f.BridgeUp {
		warns = append(warns, fmt.Sprintf("bridge %s is not up — endpoints cannot reach each other", f.Bridge))
		worst = HealthDown
	}
	for _, m := range f.Modules {
		if m.Required && !m.Loaded {
			warns = append(warns, fmt.Sprintf("kernel module %s is not loaded", m.Name))
			worst = HealthDown
		}
	}
	// A wrong sysctl is the classic silent failure here: everything looks
	// configured, and RoCE packets are dropped with no error anywhere.
	for _, s := range f.Sysctls {
		if !s.OK {
			warns = append(warns, fmt.Sprintf("%s is %q, expected %q — RoCE between local endpoints will be dropped", s.Key, s.Value, s.Expected))
			if worst == HealthUp {
				worst = HealthDegraded
			}
		}
	}
	down, degraded := 0, 0
	for _, ep := range f.Endpoints {
		switch ep.Health {
		case HealthDown:
			down++
		case HealthDegraded:
			degraded++
		}
	}
	if down > 0 {
		warns = append(warns, fmt.Sprintf("%d of %d endpoints are down", down, len(f.Endpoints)))
		worst = HealthDown
	} else if degraded > 0 && worst == HealthUp {
		worst = HealthDegraded
	}
	return worst, warns
}

// ── individual sources ──────────────────────────────────────────────────────

type rdmaLink struct {
	IfName        string `json:"ifname"`
	State         string `json:"state"`
	PhysicalState string `json:"physical_state"`
	Netdev        string `json:"netdev"`
}

func (c *Collector) rdmaLinks(ctx context.Context) map[string]rdmaLink {
	out := map[string]rdmaLink{}
	b, err := c.Runner.Run(ctx, "rdma", "-j", "link", "show")
	if err != nil {
		return out
	}
	var links []rdmaLink
	if json.Unmarshal(b, &links) != nil {
		return out
	}
	for _, l := range links {
		out[l.IfName] = l
	}
	return out
}

type netdev struct {
	IfName    string `json:"ifname"`
	MTU       int    `json:"mtu"`
	OperState string `json:"operstate"`
}

func (c *Collector) netdevs(ctx context.Context) map[string]netdev {
	out := map[string]netdev{}
	b, err := c.Runner.Run(ctx, "ip", "-j", "addr", "show")
	if err != nil {
		return out
	}
	var devs []netdev
	if json.Unmarshal(b, &devs) != nil {
		return out
	}
	for _, d := range devs {
		out[d.IfName] = d
	}
	return out
}

type container struct {
	Names  string `json:"Names"`
	State  string `json:"State"`
	Status string `json:"Status"`
}

// containers parses `docker ps` line-delimited JSON — one object per line,
// which is not a valid JSON document as a whole.
func (c *Collector) containers(ctx context.Context) map[string]container {
	out := map[string]container{}
	b, err := c.Runner.Run(ctx, "docker", "ps", "-a", "--filter", "name=rdma-", "--format", "{{json .}}")
	if err != nil {
		return out
	}
	for _, line := range strings.Split(strings.TrimSpace(string(b)), "\n") {
		if line == "" {
			continue
		}
		var ct container
		if json.Unmarshal([]byte(line), &ct) == nil {
			out[ct.Names] = ct
		}
	}
	return out
}

type tcQdisc struct {
	Kind   string `json:"kind"`
	Handle string `json:"handle"`
	Root   bool   `json:"root"`

	// RED statistics, present only on a `red` qdisc. Marked is the one
	// that matters: packets marked CE instead of dropped, i.e. the ECN
	// congestion signal working. See congestion.go.
	Marked int64 `json:"marked"`
	Early  int64 `json:"early"`
	Pdrop  int64 `json:"pdrop"`

	Options struct {
		Limit int `json:"limit"`
		Loss  *struct {
			Random struct {
				Loss float64 `json:"loss"`
			} `json:"random"`
		} `json:"loss"`
		Delay *struct {
			Delay  float64 `json:"delay"`
			Jitter float64 `json:"jitter"`
		} `json:"delay"`
		Reorder *struct {
			Reorder float64 `json:"reorder"`
		} `json:"reorder"`
		Rate *struct {
			Rate int64 `json:"rate"`
		} `json:"rate"`
	} `json:"options"`
}

// impairment reads the root qdisc on a veth. tc's JSON shape for netem
// varies across iproute2 versions, so the human-readable line is parsed as
// the fallback and always kept as Raw for display.
func (c *Collector) impairment(ctx context.Context, veth string) *Impairment {
	raw, err := c.Runner.Run(ctx, "tc", "qdisc", "show", "dev", veth)
	if err != nil {
		return nil
	}
	line := strings.TrimSpace(strings.SplitN(string(raw), "\n", 2)[0])
	if line == "" || !strings.Contains(line, "netem") {
		return nil
	}

	imp := &Impairment{Kind: "netem", Raw: line}

	b, err := c.Runner.Run(ctx, "tc", "-j", "qdisc", "show", "dev", veth)
	if err == nil {
		var qs []tcQdisc
		if json.Unmarshal(b, &qs) == nil {
			for _, q := range qs {
				if q.Kind != "netem" {
					continue
				}
				if q.Options.Loss != nil {
					imp.LossPct = q.Options.Loss.Random.Loss
				}
				if q.Options.Delay != nil {
					// tc reports delay in microseconds in JSON.
					imp.DelayMs = q.Options.Delay.Delay / 1000
					imp.JitterMs = q.Options.Delay.Jitter / 1000
				}
				if q.Options.Reorder != nil {
					imp.ReorderPct = q.Options.Reorder.Reorder
				}
			}
		}
	}
	fillImpairmentFromText(imp, line)
	return imp
}

var (
	reLoss    = regexp.MustCompile(`loss\s+([0-9.]+)%`)
	reDelay   = regexp.MustCompile(`delay\s+([0-9.]+)(m?s)(?:\s+([0-9.]+)(m?s))?`)
	reReorder = regexp.MustCompile(`reorder\s+([0-9.]+)%`)
	reRate    = regexp.MustCompile(`rate\s+(\S+)`)
)

// fillImpairmentFromText fills any field the JSON path left at zero. Older
// iproute2 omits several netem options from -j output entirely.
func fillImpairmentFromText(imp *Impairment, line string) {
	if imp.LossPct == 0 {
		if m := reLoss.FindStringSubmatch(line); m != nil {
			imp.LossPct, _ = strconv.ParseFloat(m[1], 64)
		}
	}
	if imp.DelayMs == 0 {
		if m := reDelay.FindStringSubmatch(line); m != nil {
			imp.DelayMs = toMs(m[1], m[2])
			if m[3] != "" {
				imp.JitterMs = toMs(m[3], m[4])
			}
		}
	}
	if imp.ReorderPct == 0 {
		if m := reReorder.FindStringSubmatch(line); m != nil {
			imp.ReorderPct, _ = strconv.ParseFloat(m[1], 64)
		}
	}
	if imp.Rate == "" {
		if m := reRate.FindStringSubmatch(line); m != nil {
			imp.Rate = m[1]
		}
	}
}

func toMs(v, unit string) float64 {
	f, _ := strconv.ParseFloat(v, 64)
	if unit == "s" {
		return f * 1000
	}
	return f
}

// requiredModules are the modules without which nothing in the lab works.
// ib_core and ib_uverbs load as dependencies of rdma_rxe; they are listed so
// the UI can show the whole stack rather than a single yes/no.
var requiredModules = map[string]bool{"rdma_rxe": true, "ib_core": true, "ib_uverbs": true, "rdma_ucm": false}

func (c *Collector) modules(ctx context.Context) []Module {
	loaded := map[string]Module{}
	if b, err := c.Runner.Run(ctx, "lsmod"); err == nil {
		for _, line := range strings.Split(string(b), "\n")[1:] {
			f := strings.Fields(line)
			if len(f) < 3 {
				continue
			}
			size, _ := strconv.Atoi(f[1])
			used, _ := strconv.Atoi(f[2])
			loaded[f[0]] = Module{Name: f[0], Loaded: true, Size: size, UsedBy: used}
		}
	}
	names := []string{"rdma_rxe", "ib_core", "ib_uverbs", "rdma_ucm"}
	mods := make([]Module, 0, len(names))
	for _, n := range names {
		m, ok := loaded[n]
		if !ok {
			m = Module{Name: n}
		}
		m.Required = requiredModules[n]
		mods = append(mods, m)
	}
	return mods
}

// checkedSysctls are the settings RoCE-over-veth silently depends on.
var checkedSysctls = []struct{ key, expected string }{
	{"net.ipv4.conf.all.accept_local", "1"},
	{"net.ipv4.conf.all.rp_filter", "0"},
}

func (c *Collector) sysctls(ctx context.Context) []Sysctl {
	out := make([]Sysctl, 0, len(checkedSysctls))
	for _, want := range checkedSysctls {
		s := Sysctl{Key: want.key, Expected: want.expected}
		if b, err := c.Runner.Run(ctx, "sysctl", "-n", want.key); err == nil {
			s.Value = strings.TrimSpace(string(b))
			s.OK = s.Value == want.expected
		}
		out = append(out, s)
	}
	return out
}

func (c *Collector) bridgeUp(ctx context.Context) bool {
	b, err := c.Runner.Run(ctx, "ip", "-j", "link", "show", c.Cfg.Bridge)
	if err != nil {
		return false
	}
	var devs []netdev
	if json.Unmarshal(b, &devs) != nil || len(devs) == 0 {
		return false
	}
	return devs[0].OperState == "UP" || devs[0].OperState == "UNKNOWN"
}

var (
	rePortState = regexp.MustCompile(`state:\s+(\S+)`)
	reActiveMTU = regexp.MustCompile(`active_mtu:\s+(\d+)`)
)

// portInfo asks the device itself, from inside the endpoint container.
// `rdma link show` reports the kernel's view; ibv_devinfo proves the verbs
// layer can actually open the device, which is a different claim and the one
// that catches device-cgroup mistakes.
func (c *Collector) portInfo(ctx context.Context, ep *Endpoint) (string, int) {
	if !ep.ContainerRunning {
		return "", 0
	}
	b, err := c.Runner.Run(ctx, "docker", "exec", ep.Name, "ibv_devinfo", "-d", ep.RxeDev)
	if err != nil {
		return "", 0
	}
	var state string
	var mtu int
	if m := rePortState.FindStringSubmatch(string(b)); m != nil {
		state = m[1]
	}
	if m := reActiveMTU.FindStringSubmatch(string(b)); m != nil {
		mtu, _ = strconv.Atoi(m[1])
	}
	return state, mtu
}

// settle waits for d, unless the collector is configured to skip such
// delays or the context is already done.
func (c *Collector) settle(ctx context.Context, d time.Duration) {
	if c.NoSettle {
		return
	}
	t := time.NewTimer(d)
	defer t.Stop()
	select {
	case <-t.C:
	case <-ctx.Done():
	}
}
