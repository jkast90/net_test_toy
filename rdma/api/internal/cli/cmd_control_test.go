package cli

import (
	"strings"
	"testing"
)

// ── impair ──────────────────────────────────────────────────────────────────

func TestImpairLossAppliesNetemToEveryEndpoint(t *testing.T) {
	h := newHarness(t).withEndpoints(4)
	r := h.run("impair", "loss", "1").ok()

	// With no -endpoint, impairment covers the whole fabric.
	for _, veth := range []string{"rxe-veth-a", "rxe-veth-b", "rxe-veth-c", "rxe-veth-d"} {
		r.ranCommand("tc", "qdisc", "add", "dev", veth, "netem", "loss", "1%")
	}
	r.contains("applied loss to 4")
}

func TestImpairSingleEndpoint(t *testing.T) {
	h := newHarness(t).withEndpoints(4)
	r := h.run("impair", "loss", "0.5", "-endpoint", "rdma-b").ok()

	r.ranCommand("tc", "qdisc", "add", "dev", "rxe-veth-b", "loss", "0.5%")
	r.didNotRun("qdisc", "add", "dev", "rxe-veth-a")
	r.contains("rdma-b")
}

func TestImpairDelayWithJitter(t *testing.T) {
	h := newHarness(t).withEndpoints(2)
	r := h.run("impair", "delay", "10", "2").ok()

	// Jitter needs a distribution, or netem applies a constant delay.
	r.ranCommand("netem", "delay", "10ms", "2ms", "distribution", "normal")
}

func TestImpairDelayWithoutJitter(t *testing.T) {
	h := newHarness(t).withEndpoints(2)
	r := h.run("impair", "delay", "10").ok()

	r.ranCommand("netem", "delay", "10ms")
	r.didNotRun("distribution")
}

func TestImpairReorderImpliesDelay(t *testing.T) {
	h := newHarness(t).withEndpoints(2)
	r := h.run("impair", "reorder", "5").ok()

	// netem needs a delay for reordering to mean anything at all.
	r.ranCommand("netem", "delay", "10ms", "reorder", "5%")
}

func TestImpairRate(t *testing.T) {
	h := newHarness(t).withEndpoints(2)
	r := h.run("impair", "rate", "100mbit").ok()
	r.ranCommand("netem", "rate", "100mbit")
}

func TestImpairClearDeletesQdisc(t *testing.T) {
	h := newHarness(t).withEndpoints(2)
	r := h.run("impair", "clear").ok()

	r.ranCommand("tc", "qdisc", "del", "dev", "rxe-veth-a", "root")
	r.didNotRun("qdisc", "add")
	r.contains("cleared")
}

func TestImpairReplacesRatherThanStacks(t *testing.T) {
	h := newHarness(t).withEndpoints(2)
	h.run("impair", "loss", "1").ok()

	// Applying impairment deletes any existing qdisc first: netem does not
	// stack, and adding twice fails with "File exists".
	if h.runner.countRan("qdisc", "del", "dev", "rxe-veth-a") == 0 {
		t.Errorf("expected the existing qdisc to be deleted before adding\n%s",
			strings.Join(h.runner.calls, "\n"))
	}
}

func TestImpairRejectsMissingValue(t *testing.T) {
	newHarness(t).run("impair", "loss").usageErr().errContains("percentage")
	newHarness(t).run("impair", "delay").usageErr().errContains("milliseconds")
	newHarness(t).run("impair", "rate").usageErr().errContains("rate")
}

func TestImpairRejectsNonNumericValue(t *testing.T) {
	newHarness(t).run("impair", "loss", "lots").usageErr().errContains("not a number")
}

func TestImpairRejectsUnknownKind(t *testing.T) {
	newHarness(t).run("impair", "nonsense", "1").usageErr().errContains("unknown impairment")
}

func TestImpairRejectsUnknownEndpoint(t *testing.T) {
	newHarness(t).run("impair", "loss", "1", "-endpoint", "rdma-zzz").
		failed().errContains("unknown endpoint")
}

// ── load ────────────────────────────────────────────────────────────────────

func TestLoadStartPairwisePairsEndpointsOff(t *testing.T) {
	h := newHarness(t).withEndpoints(4)
	r := h.run("load", "start", "-topology", "pairwise").ok()

	// a<->b and c<->d: every endpoint busy, flows independent.
	r.contains("rdma-a", "rdma-b", "rdma-c", "rdma-d", "pairwise")
	r.ranCommand("docker", "exec", "-d", "rdma-a", "ib_send_bw")
	r.ranCommand("docker", "exec", "-d", "rdma-c", "ib_send_bw")
}

func TestLoadStartIncastPointsEveryoneAtFirst(t *testing.T) {
	h := newHarness(t).withEndpoints(4)
	r := h.run("load", "start", "-topology", "incast").ok()

	r.contains("incast")
	// Three flows, all served by rdma-a.
	if n := strings.Count(r.Out, "rdma-a"); n < 3 {
		t.Errorf("expected rdma-a to serve every flow, saw it %d times\n%s", n, r.Out)
	}
}

func TestLoadStartUsesGIDIndexOne(t *testing.T) {
	h := newHarness(t).withEndpoints(2)
	r := h.run("load", "start").ok()
	r.ranCommand("ib_send_bw", "-x", "1")
}

func TestLoadStartClearsStaleProcessesFirst(t *testing.T) {
	h := newHarness(t).withEndpoints(2)
	r := h.run("load", "start").ok()

	// A leftover perftest server silently throttles the next run instead
	// of failing, so load must clear them before starting.
	r.ranCommand("pkill")
}

func TestLoadStartRejectsLatencyMode(t *testing.T) {
	newHarness(t).withEndpoints(2).run("load", "start", "-mode", "send-lat").
		failed().errContains("bandwidth mode")
}

func TestLoadStartRejectsUnknownTopology(t *testing.T) {
	newHarness(t).withEndpoints(2).run("load", "start", "-topology", "mesh").
		failed().errContains("unknown topology")
}

func TestLoadStopKillsPerftestEverywhere(t *testing.T) {
	h := newHarness(t).withEndpoints(4)
	r := h.run("load", "stop").ok()

	for _, ep := range []string{"rdma-a", "rdma-b", "rdma-c", "rdma-d"} {
		r.ranCommand("docker", "exec", ep, "pkill")
	}
	r.contains("stopped")
}

func TestLoadStatusWhenIdle(t *testing.T) {
	r := newHarness(t).withEndpoints(2).run("load", "status").ok()
	r.contains("no load running")
}

func TestLoadRejectsUnknownSubcommand(t *testing.T) {
	newHarness(t).run("load", "restart").usageErr().errContains("unknown load subcommand")
}

func TestLoadRequiresSubcommand(t *testing.T) {
	newHarness(t).run("load").usageErr()
}

// ── chaos ───────────────────────────────────────────────────────────────────

func TestChaosListsActionsByDefault(t *testing.T) {
	r := newHarness(t).run("chaos").ok()
	r.contains("kill-device", "kill-container", "link-down", "link-up", "restore")
}

func TestChaosKillDeviceDeletesRxeLink(t *testing.T) {
	h := newHarness(t).withEndpoints(2)
	r := h.run("chaos", "kill-device", "rdma-b").ok()

	r.ranCommand("rdma", "link", "del", "rxe_b")
	// The device is gone for good; the CLI must say so rather than
	// implying link-up would bring it back.
	r.contains("restore")
}

func TestChaosKillContainerExplainsTheDelay(t *testing.T) {
	h := newHarness(t).withEndpoints(2)
	r := h.run("chaos", "kill-container", "rdma-b").ok()

	r.ranCommand("docker", "kill", "rdma-b")
	// The delay before the survivor notices is the whole lesson.
	r.contains("retry_exceeded_err")
}

func TestChaosLinkDownAndUpAreInverses(t *testing.T) {
	h := newHarness(t).withEndpoints(2)
	r := h.run("chaos", "link-down", "rdma-b").ok()
	r.ranCommand("ip", "link", "set", "rxe-veth-b", "down")
	// link-down is recoverable, so no rebuild warning.
	r.notContains("chaos restore")

	h2 := newHarness(t).withEndpoints(2)
	r2 := h2.run("chaos", "link-up", "rdma-b").ok()
	r2.ranCommand("ip", "link", "set", "rxe-veth-b", "up")
	// But queue pairs already in ERROR stay dead.
	r2.contains("ERROR")
}

func TestChaosRestoreRebuildsLab(t *testing.T) {
	h := newHarness(t).withEndpoints(2)
	r := h.run("chaos", "restore").ok()
	r.ranCommand("rdma-lab-up")
}

func TestChaosRequiresEndpointExceptRestore(t *testing.T) {
	newHarness(t).run("chaos", "kill-device").usageErr().errContains("needs an endpoint")
}

func TestChaosRejectsUnknownAction(t *testing.T) {
	newHarness(t).run("chaos", "explode", "rdma-a").
		failed().errContains("unknown chaos action")
}

func TestChaosRejectsUnknownEndpoint(t *testing.T) {
	newHarness(t).withEndpoints(2).run("chaos", "link-down", "rdma-zzz").
		failed().errContains("unknown endpoint")
}

func TestChaosJSONShape(t *testing.T) {
	h := newHarness(t).withEndpoints(2).asJSON()
	r := h.run("chaos", "link-down", "rdma-b").ok()
	v := r.json()

	if got := jsonField(t, v, "action"); got != "link-down" {
		t.Errorf("action = %v, want link-down", got)
	}
	if got := jsonField(t, v, "recoverable"); got != true {
		t.Errorf("link-down should report recoverable=true, got %v", got)
	}
}
