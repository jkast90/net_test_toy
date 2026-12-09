package lab

import (
	"context"
	"encoding/json"
	"fmt"
	"strings"
)

// ECN congestion signalling.
//
// Real RoCE congestion control is three parts, and only the middle one can
// exist on SoftRoCE. Being explicit about which is which is the point:
//
//  1. PFC (IEEE 802.1Qbb) — link-layer pause between NIC and switch.
//     Impossible here: there is no switch, and veth has no DCB support.
//  2. ECN marking (RFC 3168) — a congested queue sets CE rather than
//     dropping. This is what EnableCongestion implements.
//  3. DCQCN reaction — the receiver returns a CNP and the sender throttles.
//     Impossible here: rxe never generates CNPs and has no rate limiter.
//
// So marks accumulate and nothing responds to them. That gap is worth
// showing rather than hiding: it is precisely why DCQCN lives in firmware.
//
// Measured on this lab: a three-second benchmark marks ~57,000 packets CE
// with zero drops, while throughput stays pinned at the shaper rate.

// CongestionInterface is one endpoint link's ECN state.
type CongestionInterface struct {
	Name         string `json:"name"`
	RedInstalled bool   `json:"redInstalled"`

	// Marked is the headline number: packets marked CE instead of dropped.
	// This is the congestion signal actually working.
	Marked int64 `json:"marked"`
	// Early is RED dropping anyway — the queue passed max, or the packet
	// was not ECN-capable so marking was not an option.
	Early int64 `json:"early"`
	// Pdrop is a tail drop: the queue was simply full.
	Pdrop int64 `json:"pdrop"`
}

// CongestionState is what GET /api/congestion returns.
type CongestionState struct {
	// ECTEnabled reports the iptables rule that marks RoCE traffic
	// ECN-capable. Without it rxe emits Not-ECT and a router may not mark
	// the packets at all, so RED would drop instead.
	ECTEnabled bool `json:"ectEnabled"`

	Interfaces  []CongestionInterface `json:"interfaces"`
	MarkedTotal int64                 `json:"markedTotal"`

	// Rate is the shaper the RED qdisc sits behind, empty when disabled.
	// RED only marks when a queue forms, and an unshaped veth never backs
	// up, so the rate limit is what makes the whole thing observable.
	Rate string `json:"rate,omitempty"`

	// Reacts is always false, and is in the wire format on purpose: a UI
	// that shows marks climbing should say plainly that nothing is acting
	// on them, or it implies a feedback loop that does not exist.
	Reacts bool `json:"reacts"`

	CollectedAt string `json:"collectedAt"`
}

// CongestionRequest turns ECN signalling on.
type CongestionRequest struct {
	// Rate is the HTB shaper, e.g. "200mbit". Empty uses the default,
	// chosen by measurement so a short benchmark marks visibly.
	Rate string `json:"rate"`
}

// DefaultCongestionRate is low enough relative to the ~4.5 Gb/s the link
// does that a three-second run backs the queue up and RED engages.
const DefaultCongestionRate = "200mbit"

// The RED statistics live on tcQdisc in collect.go, alongside the netem
// fields — both come from the same `tc -s -j qdisc show`, and its JSON is
// stable across iproute2 versions in a way the text output is not.

// Congestion reports the current ECN state of every endpoint link.
func (c *Collector) Congestion(ctx context.Context) *CongestionState {
	if c.Cfg.EndpointCount == 0 {
		c.Cfg = DefaultConfig()
	}
	st := &CongestionState{
		ECTEnabled:  c.ectRulePresent(ctx),
		CollectedAt: nowRFC3339(),
		// Never true on SoftRoCE; see the package comment.
		Reacts: false,
	}

	for _, ep := range c.Cfg.Expected() {
		ci := CongestionInterface{Name: ep.Veth}
		if q, ok := c.redQdisc(ctx, ep.Veth); ok {
			ci.RedInstalled = true
			ci.Marked, ci.Early, ci.Pdrop = q.Marked, q.Early, q.Pdrop
			st.MarkedTotal += q.Marked
		}
		st.Interfaces = append(st.Interfaces, ci)
	}
	return st
}

// redQdisc finds the RED qdisc on one interface, if any.
func (c *Collector) redQdisc(ctx context.Context, veth string) (tcQdisc, bool) {
	out, err := c.Runner.Run(ctx, "tc", "-s", "-j", "qdisc", "show", "dev", veth)
	if err != nil {
		return tcQdisc{}, false
	}
	var qdiscs []tcQdisc
	if json.Unmarshal(out, &qdiscs) != nil {
		return tcQdisc{}, false
	}
	for _, q := range qdiscs {
		if q.Kind == "red" {
			return q, true
		}
	}
	return tcQdisc{}, false
}

// ectRuleArgs is the mangle rule that makes RoCE traffic ECN-capable.
//
// It exists because rxe emits Not-ECT (tos 0x0) and exposes no ToS or DSCP
// control of its own. A router may only mark packets that already carry
// ECT, so without this RED drops instead of marking and the whole exercise
// measures nothing.
func ectRuleArgs(action, veth string) []string {
	return []string{
		"-t", "mangle", action, "POSTROUTING", "-o", veth,
		"-m", "comment", "--comment", "ntt-rdma",
		"-p", "udp", "--dport", "4791",
		"-j", "TOS", "--set-tos", "0x02",
	}
}

func (c *Collector) ectRulePresent(ctx context.Context) bool {
	for _, ep := range c.Cfg.Expected() {
		if !c.ectRulePresentFor(ctx, ep.Veth) {
			return false
		}
	}
	return true
}

func (c *Collector) ectRulePresentFor(ctx context.Context, veth string) bool {
	_, err := c.Runner.Run(ctx, "iptables", ectRuleArgs("-C", veth)...)
	return err == nil
}

// EnableCongestion marks RoCE traffic ECN-capable and installs a RED qdisc
// behind a shaper on every endpoint link.
func (c *Collector) EnableCongestion(ctx context.Context, req CongestionRequest) (*CongestionState, error) {
	if c.Cfg.EndpointCount == 0 {
		c.Cfg = DefaultConfig()
	}
	rate := req.Rate
	if rate == "" {
		rate = DefaultCongestionRate
	}
	if err := validateRate(rate); err != nil {
		return nil, err
	}

	for _, ep := range c.Cfg.Expected() {
		if !c.ectRulePresentFor(ctx, ep.Veth) {
			if _, err := c.Runner.Run(ctx, "iptables", ectRuleArgs("-A", ep.Veth)...); err != nil {
				return nil, fmt.Errorf("marking %s RoCE traffic ECT: %w", ep.Veth, err)
			}
		}
		for _, args := range redSetupCommands(ep.Veth, rate) {
			// The leading `tc qdisc del` fails on a clean interface, which
			// is expected rather than an error.
			if _, err := c.Runner.Run(ctx, "tc", args...); err != nil && !(args[0] == "qdisc" && args[1] == "del") {
				return nil, fmt.Errorf("%s: tc %s: %w", ep.Veth, strings.Join(args, " "), err)
			}
		}
	}

	st := c.Congestion(ctx)
	st.Rate = rate
	return st, nil
}

// DisableCongestion removes the qdiscs and the ECT marking rule.
func (c *Collector) DisableCongestion(ctx context.Context) *CongestionState {
	if c.Cfg.EndpointCount == 0 {
		c.Cfg = DefaultConfig()
	}
	for _, ep := range c.Cfg.Expected() {
		_, _ = c.Runner.Run(ctx, "tc", "qdisc", "del", "dev", ep.Veth, "root")
	}
	// Loop: a rule added twice would otherwise linger.
	for _, ep := range c.Cfg.Expected() {
		for c.ectRulePresentFor(ctx, ep.Veth) {
			if _, err := c.Runner.Run(ctx, "iptables", ectRuleArgs("-D", ep.Veth)...); err != nil {
				break
			}
		}
	}
	return c.Congestion(ctx)
}

// redSetupCommands builds the tc invocations for one interface.
//
// Pure, so the qdisc arithmetic is testable. HTB comes first because RED
// only marks once a queue forms, and an unshaped veth never backs up — the
// shaper is what makes the congestion observable at all.
func redSetupCommands(veth, rate string) [][]string {
	const (
		redMin   = "10000"
		redMax   = "30000"
		redLimit = "1000000"
		redBurst = "10"
	)
	return [][]string{
		{"qdisc", "del", "dev", veth, "root"},
		{"qdisc", "add", "dev", veth, "root", "handle", "1:", "htb", "default", "10", "r2q", "1"},
		{"class", "add", "dev", veth, "parent", "1:", "classid", "1:10", "htb", "rate", rate},
		{"qdisc", "add", "dev", veth, "parent", "1:10", "handle", "20:", "red",
			"limit", redLimit, "min", redMin, "max", redMax, "avpkt", "1000",
			"burst", redBurst, "ecn", "probability", "0.5", "bandwidth", rate},
	}
}

// validateRate rejects anything that is not a tc rate, since the value
// reaches a command line.
func validateRate(rate string) error {
	if rate == "" {
		return fmt.Errorf("rate must not be empty")
	}
	digits := strings.TrimRight(rate, "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ")
	unit := strings.ToLower(strings.TrimPrefix(rate, digits))
	if digits == "" {
		return fmt.Errorf("rate %q has no number", rate)
	}
	for _, r := range digits {
		if r < '0' || r > '9' {
			return fmt.Errorf("rate %q is not a number followed by a unit", rate)
		}
	}
	switch unit {
	case "bit", "kbit", "mbit", "gbit", "bps", "kbps", "mbps", "gbps":
		return nil
	default:
		return fmt.Errorf("rate %q has an unknown unit (want e.g. 200mbit)", rate)
	}
}
