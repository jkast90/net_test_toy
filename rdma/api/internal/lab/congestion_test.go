package lab

import (
	"context"
	"fmt"
	"strings"
	"testing"
)

func TestValidateRateAcceptsTcUnits(t *testing.T) {
	for _, r := range []string{"200mbit", "1gbit", "50kbit", "100bps"} {
		if err := validateRate(r); err != nil {
			t.Errorf("validateRate(%q) = %v, want nil", r, err)
		}
	}
}

func TestValidateRateRejectsJunk(t *testing.T) {
	// The rate reaches a command line, so anything that is not a plain
	// number-plus-unit must be refused rather than passed through.
	for _, r := range []string{"", "mbit", "200", "200; rm -rf /", "abc", "200 mbit"} {
		if err := validateRate(r); err == nil {
			t.Errorf("validateRate(%q) = nil, want an error", r)
		}
	}
}

func TestRedSetupInstallsShaperBeforeRed(t *testing.T) {
	// Ordering is load-bearing: RED only marks once a queue forms, and an
	// unshaped veth never backs up. If the shaper is missing or lands after
	// RED, nothing is ever marked and the feature silently does nothing.
	cmds := redSetupCommands("rxe-veth-b", "200mbit")

	var htbAt, redAt = -1, -1
	for i, c := range cmds {
		joined := strings.Join(c, " ")
		if strings.Contains(joined, "htb") && htbAt < 0 {
			htbAt = i
		}
		if strings.Contains(joined, " red ") || strings.HasSuffix(joined, " red") ||
			(strings.Contains(joined, "handle 20:") && strings.Contains(joined, "red")) {
			redAt = i
		}
	}
	if htbAt < 0 {
		t.Fatalf("no htb shaper in %v", cmds)
	}
	if redAt < 0 {
		t.Fatalf("no red qdisc in %v", cmds)
	}
	if htbAt > redAt {
		t.Errorf("htb must be installed before red, got htb at %d and red at %d", htbAt, redAt)
	}
}

func TestRedSetupEnablesECN(t *testing.T) {
	// Without `ecn` the qdisc drops rather than marks, which is the exact
	// behaviour this feature exists to replace.
	found := false
	for _, c := range redSetupCommands("rxe-veth-b", "200mbit") {
		if contains(c, "ecn") {
			found = true
		}
	}
	if !found {
		t.Error("no red qdisc with the ecn flag")
	}
}

func TestRedSetupStartsByClearingTheInterface(t *testing.T) {
	// Re-enabling over an existing qdisc must not stack a second root.
	first := redSetupCommands("rxe-veth-b", "200mbit")[0]
	if first[0] != "qdisc" || first[1] != "del" {
		t.Errorf("first command = %v, want a qdisc del", first)
	}
}

func TestRedSetupCarriesTheRateToBothHtbAndRed(t *testing.T) {
	// RED's `bandwidth` is how it converts queue length to time; if it
	// disagrees with the shaper the averaging is wrong and marking
	// misbehaves in ways that look like a tuning problem.
	rate := "50mbit"
	var sawHTB, sawRED bool
	for _, c := range redSetupCommands("rxe-veth-b", rate) {
		j := strings.Join(c, " ")
		if strings.Contains(j, "htb rate "+rate) {
			sawHTB = true
		}
		if strings.Contains(j, "bandwidth "+rate) {
			sawRED = true
		}
	}
	if !sawHTB || !sawRED {
		t.Errorf("rate %q must reach both htb (%v) and red bandwidth (%v)", rate, sawHTB, sawRED)
	}
}

func TestECTRuleTargetsRoCETrafficOnly(t *testing.T) {
	// Marking everything ECT would change the behaviour of unrelated
	// traffic in the VM. The rule must be scoped to UDP/4791.
	args := strings.Join(ectRuleArgs("-A", "rxe-veth-a"), " ")
	for _, want := range []string{"mangle", "POSTROUTING", "udp", "--dport 4791", "--set-tos 0x02", "-o rxe-veth-a", "--comment ntt-rdma"} {
		if !strings.Contains(args, want) {
			t.Errorf("rule %q missing %q", args, want)
		}
	}
}

func TestEnableCongestionRejectsABadRate(t *testing.T) {
	f := &fakeRunner{}
	c := &Collector{Runner: f, Cfg: DefaultConfig()}
	if _, err := c.EnableCongestion(context.Background(), CongestionRequest{Rate: "; reboot"}); err == nil {
		t.Fatal("expected a bad rate to be rejected")
	}
	if len(f.call) != 0 {
		t.Errorf("a rejected rate still ran commands: %v", f.call)
	}
}

func TestCongestionAlwaysReportsNoReaction(t *testing.T) {
	// Reacts is false on purpose and permanently: ECN marking works here,
	// but the DCQCN response lives in NIC firmware rxe does not have. A UI
	// that omits this implies a feedback loop that does not exist.
	c := &Collector{Runner: &fakeRunner{}, Cfg: DefaultConfig()}
	if c.Congestion(context.Background()).Reacts {
		t.Error("Reacts must be false on SoftRoCE")
	}
}

func TestEnableCongestionReportsFailedQdiscAdd(t *testing.T) {
	f := &fakeRunner{err: map[string]error{
		"tc qdisc add dev rxe-veth-a root handle 1: htb default 10 r2q 1": fmt.Errorf("qdisc unavailable"),
	}}
	c := &Collector{Runner: f, Cfg: DefaultConfig()}
	if _, err := c.EnableCongestion(context.Background(), CongestionRequest{}); err == nil || !strings.Contains(err.Error(), "qdisc unavailable") {
		t.Fatalf("qdisc add failure was hidden: %v", err)
	}
}

func TestEnableCongestionScopesEveryRuleToAnEndpoint(t *testing.T) {
	f := &fakeRunner{err: map[string]error{}}
	c := &Collector{Runner: f, Cfg: DefaultConfig()}
	for _, ep := range c.Cfg.Expected() {
		f.err["iptables "+strings.Join(ectRuleArgs("-C", ep.Veth), " ")] = fmt.Errorf("not installed")
	}
	if _, err := c.EnableCongestion(context.Background(), CongestionRequest{}); err != nil {
		t.Fatal(err)
	}
	added := 0
	for _, call := range f.call {
		if !strings.HasPrefix(call, "iptables ") {
			continue
		}
		if !strings.Contains(call, "-o rxe-veth-") || !strings.Contains(call, "--comment ntt-rdma") {
			t.Fatalf("unscoped ECN command: %s", call)
		}
		if strings.Contains(call, "-A POSTROUTING") {
			added++
		}
	}
	if added != 4 {
		t.Fatalf("added %d rules, want one per endpoint", added)
	}
}
