package lab

import (
	"reflect"
	"strings"
	"testing"
)

// Tests for the pure helpers extracted out of the I/O methods. These are the
// parts where a mistake produces a plausible-looking wrong answer rather than
// an obvious failure, which is exactly what makes them worth pinning.

func TestPerftestArgsAlwaysSelectsTheRoCEv2GID(t *testing.T) {
	// GID index 0 is the link-local IPv6 GID and does not route between
	// these endpoints. Using it makes the connection hang with no error at
	// all, so this flag is the single most important one to get right.
	args := BenchRequest{Mode: ModeSend}.perftestArgs()
	if !hasFlagValue(args, "-x", "1") {
		t.Errorf("args = %v, want -x 1", args)
	}
}

func TestPerftestArgsOmitsReportGbitsForLatency(t *testing.T) {
	// The latency tools have no --report_gbits flag and refuse to start if
	// given it, so the mode has to gate it.
	bw := BenchRequest{Mode: ModeWrite}.perftestArgs()
	if !contains(bw, "--report_gbits") {
		t.Errorf("bandwidth args = %v, want --report_gbits", bw)
	}
	lat := BenchRequest{Mode: ModeWriteLat}.perftestArgs()
	if contains(lat, "--report_gbits") {
		t.Errorf("latency args = %v, must not contain --report_gbits", lat)
	}
}

func TestPerftestArgsOmitsUnsetOptions(t *testing.T) {
	// A zero duration or size means "perftest default", not "-D 0", which
	// would run a zero-length benchmark.
	args := BenchRequest{Mode: ModeSend}.perftestArgs()
	for _, flag := range []string{"-D", "-s"} {
		if contains(args, flag) {
			t.Errorf("args = %v, must not contain %s when unset", args, flag)
		}
	}
}

func TestPerftestArgsCarriesExtraArgsLast(t *testing.T) {
	// Tune sweeps ride on ExtraArgs; they must survive into the command.
	args := BenchRequest{Mode: ModeSend, MsgSize: 4096, ExtraArgs: []string{"-q", "4"}}.perftestArgs()
	if !hasFlagValue(args, "-s", "4096") || !hasFlagValue(args, "-q", "4") {
		t.Errorf("args = %v, want both -s 4096 and -q 4", args)
	}
}

func TestDockerExecArgsServerDetachesAndDoesNotConnect(t *testing.T) {
	ep := Endpoint{Name: "rdma-a", RxeDev: "rxe_a", IP: "10.55.0.1"}
	got := dockerExecArgs(ep, "ib_send_bw", true, []string{"-x", "1"}, "")

	want := []string{"exec", "-d", "rdma-a", "ib_send_bw", "-d", "rxe_a", "-x", "1"}
	if !reflect.DeepEqual(got, want) {
		t.Errorf("got  %v\nwant %v", got, want)
	}
}

func TestDockerExecArgsClientPutsPeerIPLast(t *testing.T) {
	// perftest takes the peer address as a positional argument and it must
	// come after every flag; misplacing it produces a confusing usage error.
	ep := Endpoint{Name: "rdma-b", RxeDev: "rxe_b", IP: "10.55.0.2"}
	got := dockerExecArgs(ep, "ib_send_bw", false, []string{"-x", "1", "-s", "64"}, "10.55.0.1")

	if got[len(got)-1] != "10.55.0.1" {
		t.Errorf("peer IP must be last, got %v", got)
	}
	if contains(got, "-d") && got[1] == "-d" {
		t.Errorf("client must not be detached, got %v", got)
	}
}

func TestLoadPairsPairwiseLeavesOddEndpointIdle(t *testing.T) {
	// A flow to itself would measure loopback rather than the fabric, so an
	// unpaired endpoint is deliberately left out.
	eps := endpoints("rdma-a", "rdma-b", "rdma-c")
	pairs, err := loadPairs(LoadPairwise, eps)
	if err != nil {
		t.Fatalf("loadPairs: %v", err)
	}
	if len(pairs) != 1 {
		t.Fatalf("got %d pairs from 3 endpoints, want 1", len(pairs))
	}
	if pairs[0][0].Name != "rdma-a" || pairs[0][1].Name != "rdma-b" {
		t.Errorf("pair = %s->%s, want rdma-a->rdma-b", pairs[0][0].Name, pairs[0][1].Name)
	}
}

func TestLoadPairsIncastPointsEveryoneAtTheFirst(t *testing.T) {
	eps := endpoints("rdma-a", "rdma-b", "rdma-c", "rdma-d")
	pairs, err := loadPairs(LoadIncast, eps)
	if err != nil {
		t.Fatalf("loadPairs: %v", err)
	}
	if len(pairs) != 3 {
		t.Fatalf("got %d pairs from 4 endpoints, want 3 senders", len(pairs))
	}
	for _, p := range pairs {
		if p[0].Name != "rdma-a" {
			t.Errorf("server = %s, want every flow to target rdma-a", p[0].Name)
		}
		if p[1].Name == "rdma-a" {
			t.Error("the receiver must not also be a sender")
		}
	}
}

func TestLoadPairsRejectsBadInput(t *testing.T) {
	if _, err := loadPairs(LoadPairwise, endpoints("only-one")); err == nil {
		t.Error("expected an error with fewer than 2 endpoints")
	}
	if _, err := loadPairs("mesh", endpoints("a", "b")); err == nil {
		t.Error("expected an error for an unknown topology")
	}
}

func TestFillFlowRatesComputesBitsFromPacketDelta(t *testing.T) {
	flows := []LoadFlow{{Client: "rdma-b"}}
	// 1000 packets in one second at a 1024-byte MTU = 1000*1024*8 bits.
	fillFlowRates(flows,
		map[string]int64{"rdma-b": 5000},
		map[string]int64{"rdma-b": 6000},
		1.0)

	want := 1000.0 * loadMTUBytes * 8 / 1e9
	if flows[0].GbPerSec != want {
		t.Errorf("GbPerSec = %v, want %v", flows[0].GbPerSec, want)
	}
}

func TestFillFlowRatesIgnoresACounterReset(t *testing.T) {
	// Recreating the rxe device restarts its counters at zero. Subtracting
	// naively gives a large negative rate, which would render as a spike.
	flows := []LoadFlow{{Client: "rdma-b"}}
	fillFlowRates(flows,
		map[string]int64{"rdma-b": 900000},
		map[string]int64{"rdma-b": 12},
		1.0)

	if flows[0].GbPerSec != 0 {
		t.Errorf("GbPerSec = %v after a counter reset, want 0", flows[0].GbPerSec)
	}
}

func TestFillFlowRatesIgnoresZeroElapsed(t *testing.T) {
	// Two samples in the same instant would divide by zero.
	flows := []LoadFlow{{Client: "rdma-b"}}
	fillFlowRates(flows,
		map[string]int64{"rdma-b": 1},
		map[string]int64{"rdma-b": 100},
		0)

	if flows[0].GbPerSec != 0 {
		t.Errorf("GbPerSec = %v with zero elapsed time, want 0", flows[0].GbPerSec)
	}
}

func TestFillFlowRatesLeavesUnknownFlowsAtZero(t *testing.T) {
	// A device deleted between samples has no current reading. Inventing a
	// rate for a dead endpoint would be worse than showing none.
	flows := []LoadFlow{{Client: "rdma-b"}, {Client: "rdma-d"}}
	fillFlowRates(flows,
		map[string]int64{"rdma-b": 0, "rdma-d": 0},
		map[string]int64{"rdma-b": 1000}, // rdma-d missing
		1.0)

	if flows[0].GbPerSec == 0 {
		t.Error("rdma-b had both samples and should have a rate")
	}
	if flows[1].GbPerSec != 0 {
		t.Errorf("rdma-d = %v, want 0 when it has no current sample", flows[1].GbPerSec)
	}
}

func TestCounterDeltasFlagsOnlyErrorCounters(t *testing.T) {
	prev := map[string]int64{"sent_pkts": 100, "rcvd_seq_err": 0}
	cur := map[string]int64{"sent_pkts": 500, "rcvd_seq_err": 0}

	deltas, errsMoved := counterDeltas(prev, cur)
	if deltas["sent_pkts"] != 400 {
		t.Errorf("sent_pkts delta = %d, want 400", deltas["sent_pkts"])
	}
	// Traffic moving is not an error; only the error counters count.
	if errsMoved {
		t.Error("packets moving must not set ErrorsMoved")
	}

	cur["rcvd_seq_err"] = 12
	if _, errsMoved = counterDeltas(prev, cur); !errsMoved {
		t.Error("rcvd_seq_err moving must set ErrorsMoved")
	}
}

func TestCounterDeltasClampsACounterReset(t *testing.T) {
	// Same reset case as the flow rates: negative deltas are not real.
	deltas, errsMoved := counterDeltas(
		map[string]int64{"rcvd_seq_err": 5000},
		map[string]int64{"rcvd_seq_err": 3},
	)
	if deltas["rcvd_seq_err"] != 0 {
		t.Errorf("delta = %d after a reset, want 0", deltas["rcvd_seq_err"])
	}
	if errsMoved {
		t.Error("a counter reset must not be reported as an error moving")
	}
}

func TestCounterDeltasHandlesANewCounter(t *testing.T) {
	// A counter absent from the previous sample (a device that just
	// appeared) has no meaningful delta.
	deltas, _ := counterDeltas(
		map[string]int64{},
		map[string]int64{"sent_pkts": 900},
	)
	if deltas["sent_pkts"] != 0 {
		t.Errorf("delta = %d for a previously-unseen counter, want 0", deltas["sent_pkts"])
	}
}

// --- helpers ---------------------------------------------------------------

func endpoints(names ...string) []Endpoint {
	eps := make([]Endpoint, 0, len(names))
	for i, n := range names {
		eps = append(eps, Endpoint{
			Name:   n,
			RxeDev: "rxe_" + strings.TrimPrefix(n, "rdma-"),
			IP:     "10.55.0." + itoa(i+1),
		})
	}
	return eps
}

func itoa(v int) string {
	if v == 0 {
		return "0"
	}
	var b []byte
	for v > 0 {
		b = append([]byte{byte('0' + v%10)}, b...)
		v /= 10
	}
	return string(b)
}

func contains(hay []string, needle string) bool {
	for _, s := range hay {
		if s == needle {
			return true
		}
	}
	return false
}

// hasFlagValue reports whether args contains flag immediately followed by val.
func hasFlagValue(args []string, flag, val string) bool {
	for i := 0; i+1 < len(args); i++ {
		if args[i] == flag && args[i+1] == val {
			return true
		}
	}
	return false
}
