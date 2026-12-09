package cli

import (
	"strings"
	"testing"
)

// healthyLab wires up a fake runner answering every source the fabric
// collector reads, so a test only has to override what it cares about.
func healthyLab(t *testing.T) *harness {
	t.Helper()
	h := newHarness(t)
	h.runner.
		respond(fxRDMALinks, "rdma", "-j", "link", "show").
		respond(fxBridgeUp, "ip", "-j", "link", "show", "rdma-br0").
		respond(fxNetdevs, "ip", "-j", "addr").
		respond(fxContainers, "docker", "ps").
		respond(fxLsmod, "lsmod").
		respond(fxDevinfo, "ibv_devinfo").
		respond(fxQdiscClean, "tc", "qdisc", "show").
		respond("1", "sysctl", "-n", "net.ipv4.conf.all.accept_local").
		respond("0", "sysctl", "-n", "net.ipv4.conf.all.rp_filter").
		respond("0", "sysctl", "-n").
		respond(fxQP, "rdma", "-j", "resource", "show", "qp")
	return h
}

func TestFabricHealthy(t *testing.T) {
	r := healthyLab(t).run("fabric").ok()

	r.contains(
		"rdma-a", "rdma-b", "rdma-c", "rdma-d",
		"10.55.0.1", "rxe_a", "rdma-br0",
		"ACTIVE", "running", "clean",
	)

	// A healthy fabric should not be reporting problems.
	r.notContains("warning:", "x down")
}

func TestFabricShowsBrokenEndpoint(t *testing.T) {
	h := healthyLab(t)
	// Override two sources so rdma-b looks like `chaos kill-container`
	// followed by the link going down.
	h.runner.responses = nil
	h.runner.
		respond(fxRDMALinksOneDown, "rdma", "-j", "link", "show").
		respond(fxBridgeUp, "ip", "-j", "link", "show", "rdma-br0").
		respond(fxNetdevs, "ip", "-j", "addr").
		respond(fxContainersOneDead, "docker", "ps").
		respond(fxLsmod, "lsmod").
		respond(fxDevinfo, "ibv_devinfo").
		respond(fxQdiscClean, "tc", "qdisc", "show").
		respond("1", "sysctl", "-n", "accept_local").
		respond("0", "sysctl", "-n")

	r := h.run("fabric").ok()
	// The dead endpoint must be visibly distinguishable from the others.
	r.contains("DOWN", "Exited")
}

func TestFabricShowsImpairment(t *testing.T) {
	h := healthyLab(t)
	h.runner.prepend(fxQdiscLoss, "tc", "qdisc", "show")

	r := h.run("fabric").ok()
	// The whole point of the impairment column: 1% loss must be legible
	// without reading the raw tc line.
	r.contains("loss 1%")
}

func TestFabricJSON(t *testing.T) {
	r := healthyLab(t).asJSON().run("fabric").ok()
	v := r.json()

	if got := jsonField(t, v, "bridge"); got != "rdma-br0" {
		t.Errorf("bridge = %v, want rdma-br0", got)
	}
	if got := jsonField(t, v, "endpoints", "0", "name"); got != "rdma-a" {
		t.Errorf("first endpoint = %v, want rdma-a", got)
	}
	// Health is computed agent-side precisely so the UI does not have to
	// re-derive it; assert it actually arrives.
	if got := jsonField(t, v, "endpoints", "0", "health"); got != "up" {
		t.Errorf("health = %v, want up", got)
	}
}

func TestEndpointsGeneratedFromCount(t *testing.T) {
	// The endpoint list is derived, not discovered, so this needs no
	// runner responses at all.
	r := newHarness(t).withEndpoints(2).run("endpoints").ok()
	r.contains("rdma-a", "rdma-b", "10.55.0.1", "10.55.0.2", "rxe-veth-a")
	r.notContains("rdma-c")

	r = newHarness(t).withEndpoints(6).run("endpoints").ok()
	r.contains("rdma-f", "10.55.0.6")
}

func TestEndpointsJSON(t *testing.T) {
	r := newHarness(t).withEndpoints(2).asJSON().run("endpoints").ok()
	v := r.json()
	if got := jsonField(t, v, "1", "rxeDev"); got != "rxe_b" {
		t.Errorf("second device = %v, want rxe_b", got)
	}
}

func TestConfigReflectsFlags(t *testing.T) {
	r := newHarness(t).withEndpoints(8).run("config").ok()
	r.contains("8", "10.55.0.0/24", "rdma-br0")
}

func TestQPListsStates(t *testing.T) {
	r := healthyLab(t).run("qp").ok()
	r.contains("rxe_a", "17", "RC", "RTS", "ib_send_bw")
}

func TestQPShowsErrorState(t *testing.T) {
	h := healthyLab(t)
	h.runner.prepend(fxQPError, "resource", "show", "qp")

	r := h.run("qp").ok()
	// ERR is the state that matters: it does not recover on its own.
	r.contains("ERR")
}

func TestQPEmptyIsNotAnError(t *testing.T) {
	h := newHarness(t)
	h.runner.respond("[]", "resource", "show", "qp")
	r := h.run("qp").ok()
	r.contains("no queue pairs")
}

func TestQPEmptyJSONIsArrayNotNull(t *testing.T) {
	h := newHarness(t).asJSON()
	h.runner.respond("[]", "resource", "show", "qp")
	r := h.run("qp").ok()
	// A nil slice would marshal as null and break a client doing
	// `for (const q of qps)`.
	if strings.TrimSpace(r.Out) != "[]" {
		t.Errorf("empty qp JSON = %q, want []", strings.TrimSpace(r.Out))
	}
}

// impairedLab wires the two calls the impairment reader makes: the text
// line and the JSON view.
func impairedLab(t *testing.T, text, jsonOut string) *harness {
	t.Helper()
	h := healthyLab(t)
	h.runner.prepend(jsonOut, "tc", "-j", "qdisc", "show")
	h.runner.prepend(text, "tc", "qdisc", "show")
	return h
}

func TestFabricParsesLossFromTextWhenJSONOmitsIt(t *testing.T) {
	// Older iproute2 reports netem options only in the text line. Losing
	// them would make an impaired link display as clean, which is exactly
	// the wrong answer while debugging a throughput collapse.
	r := impairedLab(t, fxQdiscTextLoss, fxQdiscJSONBare).run("fabric").ok()
	r.contains("loss 2.5%")
}

func TestFabricParsesDelayAndJitterFromText(t *testing.T) {
	r := impairedLab(t, fxQdiscTextDelay, fxQdiscJSONBare).run("fabric").ok()
	r.contains("delay 10ms", "2ms")
}

func TestFabricConvertsSecondsToMilliseconds(t *testing.T) {
	// tc prints "delay 1s" for a whole second; the UI works in ms.
	r := impairedLab(t, fxQdiscTextDelaySeconds, fxQdiscJSONBare).run("fabric").ok()
	r.contains("delay 1000ms")
}

func TestFabricCleanQdiscIsNotImpairment(t *testing.T) {
	// A noqueue qdisc is the absence of impairment, not a kind of it.
	r := impairedLab(t, fxQdiscTextClean, fxQdiscJSONBare).run("fabric").ok()
	r.contains("clean")
	r.notContains("netem")
}
