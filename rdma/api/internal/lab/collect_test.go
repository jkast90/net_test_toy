package lab

import (
	"context"
	"testing"
)

// These reuse fakeRunner and testCollector from chaos_test.go: one harness
// per package, keyed on the exact command line.

// impairCollector wires the two calls the impairment reader makes for one
// veth -- the text line and the JSON view -- and disables settling delays.
func impairCollector(veth, text, js string) *Collector {
	f := &fakeRunner{out: map[string][]byte{
		"tc qdisc show dev " + veth:    []byte(text),
		"tc -j qdisc show dev " + veth: []byte(js),
	}}
	c := testCollector(f)
	c.Cfg = Config{EndpointCount: 2, Subnet: "10.55.0", SubnetCIDR: 24, Bridge: "rdma-br0"}
	c.NoSettle = true
	return c
}

// ── impairment parsing ──────────────────────────────────────────────────────

// tc's JSON shape for netem varies across iproute2 versions. When the
// options are present the JSON is authoritative; when they are missing the
// human-readable line is the only source. Getting this wrong makes an
// impaired link display as clean, which is the worst possible answer while
// debugging a throughput collapse.

func TestImpairmentFromJSON(t *testing.T) {
	const text = `qdisc netem 8001: root refcnt 2 limit 1000 loss 1%`
	const js = `[{"kind":"netem","handle":"8001:","root":true,` +
		`"options":{"limit":1000,"loss":{"random":{"loss":1.0}}}}]`

	imp := impairCollector("rxe-veth-a", text, js).impairment(context.Background(), "rxe-veth-a")
	if imp == nil {
		t.Fatal("expected an impairment, got nil")
	}
	if imp.LossPct != 1.0 {
		t.Errorf("LossPct = %v, want 1.0", imp.LossPct)
	}
	// Raw is kept for display regardless of which path filled the fields.
	if imp.Raw != text {
		t.Errorf("Raw = %q, want the tc line", imp.Raw)
	}
}

func TestImpairmentFallsBackToTextWhenJSONOmitsOptions(t *testing.T) {
	// Older iproute2: the kind is in the JSON but the options are not.
	const text = `qdisc netem 8001: root refcnt 2 limit 1000 loss 2.5%`
	const js = `[{"kind":"netem","handle":"8001:","root":true,"options":{"limit":1000}}]`

	imp := impairCollector("rxe-veth-a", text, js).impairment(context.Background(), "rxe-veth-a")
	if imp == nil {
		t.Fatal("expected an impairment, got nil")
	}
	if imp.LossPct != 2.5 {
		t.Errorf("LossPct = %v, want 2.5 parsed from the text line", imp.LossPct)
	}
}

func TestImpairmentDelayAndJitterFromText(t *testing.T) {
	const text = `qdisc netem 8001: root refcnt 2 limit 1000 delay 10ms  2ms`
	const js = `[{"kind":"netem","handle":"8001:","root":true,"options":{"limit":1000}}]`

	imp := impairCollector("rxe-veth-a", text, js).impairment(context.Background(), "rxe-veth-a")
	if imp.DelayMs != 10 {
		t.Errorf("DelayMs = %v, want 10", imp.DelayMs)
	}
	if imp.JitterMs != 2 {
		t.Errorf("JitterMs = %v, want 2", imp.JitterMs)
	}
}

func TestImpairmentJSONDelayIsMicroseconds(t *testing.T) {
	// tc reports delay in microseconds in its JSON but milliseconds in
	// its text. A missing /1000 here shows 10ms of latency as 10000ms.
	const text = `qdisc netem 8001: root refcnt 2 limit 1000 delay 10ms`
	const js = `[{"kind":"netem","handle":"8001:","root":true,` +
		`"options":{"limit":1000,"delay":{"delay":10000,"jitter":2000}}}]`

	imp := impairCollector("rxe-veth-a", text, js).impairment(context.Background(), "rxe-veth-a")
	if imp.DelayMs != 10 {
		t.Errorf("DelayMs = %v, want 10 (10000us / 1000)", imp.DelayMs)
	}
	if imp.JitterMs != 2 {
		t.Errorf("JitterMs = %v, want 2 (2000us / 1000)", imp.JitterMs)
	}
}

func TestImpairmentCleanQdiscIsNil(t *testing.T) {
	// noqueue is the absence of impairment, not a kind of it. Returning a
	// non-nil Impairment here would mark every healthy endpoint degraded.
	c := impairCollector("rxe-veth-a",
		"qdisc noqueue 0: root refcnt 2",
		`[{"kind":"noqueue","handle":"0:","root":true,"options":{}}]`)

	if imp := c.impairment(context.Background(), "rxe-veth-a"); imp != nil {
		t.Errorf("clean link reported impairment: %+v", imp)
	}
}

func TestToMsUnitConversion(t *testing.T) {
	cases := []struct {
		v, unit string
		want    float64
	}{
		{"10", "ms", 10},
		{"1", "s", 1000},  // whole seconds are reported as "1s"
		{"0.5", "s", 500}, // and fractional ones as "0.5s"
		{"2.5", "ms", 2.5},
	}
	for _, c := range cases {
		if got := toMs(c.v, c.unit); got != c.want {
			t.Errorf("toMs(%q, %q) = %v, want %v", c.v, c.unit, got, c.want)
		}
	}
}

// ── health rollups ──────────────────────────────────────────────────────────

// Health is computed here rather than in TypeScript precisely so the rules
// live in one place. These pin what each state means.

func TestEndpointHealth(t *testing.T) {
	base := func() *Endpoint {
		return &Endpoint{
			LinkState: "ACTIVE", PortState: "PORT_ACTIVE",
			NetdevUP: true, ContainerRunning: true,
		}
	}

	if got := endpointHealth(base()); got != HealthUp {
		t.Errorf("a fully working endpoint = %v, want up", got)
	}

	// No rxe device at all: the device was never created or was deleted.
	ep := base()
	ep.LinkState = ""
	if got := endpointHealth(ep); got != HealthDown {
		t.Errorf("missing link = %v, want down", got)
	}

	ep = base()
	ep.ContainerRunning = false
	if got := endpointHealth(ep); got != HealthDown {
		t.Errorf("stopped container = %v, want down", got)
	}

	ep = base()
	ep.NetdevUP = false
	if got := endpointHealth(ep); got != HealthDown {
		t.Errorf("down netdev = %v, want down", got)
	}

	// The device exists but the link is not active: degraded, not down.
	ep = base()
	ep.LinkState = "DOWN"
	if got := endpointHealth(ep); got != HealthDegraded {
		t.Errorf("inactive link = %v, want degraded", got)
	}

	// Impairment is deliberate, so it is degraded rather than down --
	// the lab is working as asked, just not cleanly.
	ep = base()
	ep.Impairment = &Impairment{Kind: "netem", LossPct: 1}
	if got := endpointHealth(ep); got != HealthDegraded {
		t.Errorf("impaired endpoint = %v, want degraded", got)
	}
}

func TestFabricHealthBridgeDownIsFatal(t *testing.T) {
	f := &Fabric{Bridge: "rdma-br0", BridgeUp: false}
	h, warns := fabricHealth(f)

	if h != HealthDown {
		t.Errorf("health = %v, want down when the bridge is down", h)
	}
	if len(warns) == 0 {
		t.Error("expected a warning explaining the bridge is down")
	}
}

func TestFabricHealthMissingRequiredModuleIsFatal(t *testing.T) {
	f := &Fabric{
		Bridge: "rdma-br0", BridgeUp: true,
		Modules: []Module{{Name: "rdma_rxe", Required: true, Loaded: false}},
	}
	h, warns := fabricHealth(f)

	if h != HealthDown {
		t.Errorf("health = %v, want down without rdma_rxe", h)
	}
	if len(warns) == 0 {
		t.Error("expected a warning naming the missing module")
	}
}

func TestFabricHealthWrongSysctlIsDegradedAndWarned(t *testing.T) {
	// The classic silent failure: everything looks configured, and RoCE
	// packets are dropped with no error anywhere. A warning is the only
	// way the user ever finds out.
	f := &Fabric{
		Bridge: "rdma-br0", BridgeUp: true,
		Sysctls: []Sysctl{{
			Key: "net.ipv4.conf.all.accept_local", Value: "0", Expected: "1", OK: false,
		}},
	}
	h, warns := fabricHealth(f)

	if h != HealthDegraded {
		t.Errorf("health = %v, want degraded", h)
	}
	if len(warns) != 1 {
		t.Fatalf("expected exactly one warning, got %d", len(warns))
	}
}

func TestFabricHealthCleanFabricHasNoWarnings(t *testing.T) {
	f := &Fabric{
		Bridge: "rdma-br0", BridgeUp: true,
		Modules: []Module{{Name: "rdma_rxe", Required: true, Loaded: true}},
		Sysctls: []Sysctl{{Key: "k", Value: "1", Expected: "1", OK: true}},
		Endpoints: []Endpoint{
			{Name: "rdma-a", Health: HealthUp},
			{Name: "rdma-b", Health: HealthUp},
		},
	}
	h, warns := fabricHealth(f)

	if h != HealthUp {
		t.Errorf("health = %v, want up", h)
	}
	if len(warns) != 0 {
		t.Errorf("clean fabric produced warnings: %v", warns)
	}
}

// ── config ──────────────────────────────────────────────────────────────────

// Endpoint identity is generated by the same rule the Ansible playbook
// uses, so the agent and the playbook cannot disagree about what the lab
// contains. If this drifts, every lookup silently targets the wrong host.
func TestConfigExpectedMatchesPlaybookRule(t *testing.T) {
	cfg := Config{EndpointCount: 3, Subnet: "10.55.0", SubnetCIDR: 24}
	eps := cfg.Expected()

	if len(eps) != 3 {
		t.Fatalf("got %d endpoints, want 3", len(eps))
	}
	want := []Endpoint{
		{Name: "rdma-a", IP: "10.55.0.1", Veth: "rxe-veth-a", RxeDev: "rxe_a"},
		{Name: "rdma-b", IP: "10.55.0.2", Veth: "rxe-veth-b", RxeDev: "rxe_b"},
		{Name: "rdma-c", IP: "10.55.0.3", Veth: "rxe-veth-c", RxeDev: "rxe_c"},
	}
	for i, w := range want {
		if eps[i].Name != w.Name || eps[i].IP != w.IP ||
			eps[i].Veth != w.Veth || eps[i].RxeDev != w.RxeDev {
			t.Errorf("endpoint %d = %+v, want %+v", i, eps[i], w)
		}
	}
}

func TestConfigExpectedCapsAtTheAlphabet(t *testing.T) {
	// One letter per endpoint, so 26 is the ceiling. Asking for more must
	// clamp rather than index past the end of the letters string.
	eps := Config{EndpointCount: 40, Subnet: "10.55.0"}.Expected()
	if len(eps) != 26 {
		t.Errorf("got %d endpoints, want 26", len(eps))
	}
	if eps[25].Name != "rdma-z" {
		t.Errorf("last endpoint = %s, want rdma-z", eps[25].Name)
	}
}
