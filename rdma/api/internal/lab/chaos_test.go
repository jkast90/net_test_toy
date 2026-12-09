package lab

import (
	"context"
	"errors"
	"strings"
	"testing"
)

// fakeRunner records the commands it was asked to run and replays canned
// output, so the collector can be exercised without a live kernel.
type fakeRunner struct {
	out  map[string][]byte // command line -> stdout
	err  map[string]error
	call []string
}

func (f *fakeRunner) Run(_ context.Context, name string, args ...string) ([]byte, error) {
	key := strings.Join(append([]string{name}, args...), " ")
	f.call = append(f.call, key)
	if e, ok := f.err[key]; ok {
		return nil, e
	}
	return f.out[key], nil
}

func testCollector(f *fakeRunner) *Collector {
	return &Collector{Runner: f, Cfg: DefaultConfig()}
}

func TestQueuePairsParsesRdmaJSON(t *testing.T) {
	// Trimmed from real `rdma -j resource show qp` output. Note the GSI QP
	// with no pid: every device has one, and it is not a fault.
	const out = `[
      {"ifindex":4,"ifname":"rxe_a","port":1,"lqpn":19,"type":"RC","state":"RTS","pid":26618,"comm":"ib_send_bw"},
      {"ifindex":4,"ifname":"rxe_a","port":1,"lqpn":1,"type":"GSI","state":"RTS","comm":"ib_core"},
      {"ifindex":5,"ifname":"rxe_b","port":1,"lqpn":17,"type":"RC","state":"ERR","pid":900,"comm":"ib_send_bw"}
    ]`
	f := &fakeRunner{out: map[string][]byte{
		"rdma -j resource show qp": []byte(out),
	}}

	qps := testCollector(f).QueuePairs(context.Background())
	if len(qps) != 3 {
		t.Fatalf("got %d queue pairs, want 3", len(qps))
	}

	// Sorted by device then QPN, so the GSI QP (qpn 1) comes first.
	if qps[0].Device != "rxe_a" || qps[0].QPN != 1 || qps[0].Type != "GSI" {
		t.Errorf("first QP = %+v, want rxe_a qpn 1 GSI", qps[0])
	}
	if !qps[0].Healthy {
		t.Error("RTS queue pair should be healthy")
	}

	// The ERR queue pair is the one that matters: it is what a QP looks
	// like after it exhausts its retry count, and it never recovers.
	last := qps[2]
	if last.State != "ERR" {
		t.Errorf("last QP state = %q, want ERR", last.State)
	}
	if last.Healthy {
		t.Error("ERR queue pair must not be reported healthy")
	}
}

func TestQueuePairsEmptyWhenIdle(t *testing.T) {
	// An idle lab genuinely has no queue pairs. That is not an error, and
	// it must not be reported as one.
	f := &fakeRunner{out: map[string][]byte{
		"rdma -j resource show qp": []byte(`[]`),
	}}
	if qps := testCollector(f).QueuePairs(context.Background()); len(qps) != 0 {
		t.Fatalf("got %d queue pairs from an idle lab, want 0", len(qps))
	}
}

func TestQueuePairsSurvivesBadOutput(t *testing.T) {
	// rdma-core versions differ; unparseable output should yield nothing
	// rather than panicking the whole fabric view.
	f := &fakeRunner{out: map[string][]byte{
		"rdma -j resource show qp": []byte("not json"),
	}}
	if qps := testCollector(f).QueuePairs(context.Background()); qps != nil {
		t.Fatalf("got %v, want nil for unparseable output", qps)
	}
}

func TestChaosRejectsUnknownAction(t *testing.T) {
	f := &fakeRunner{}
	_, err := testCollector(f).Chaos(context.Background(), ChaosRequest{Action: "rm -rf"})
	if err == nil {
		t.Fatal("expected an error for an unknown action")
	}
	if len(f.call) != 0 {
		t.Errorf("unknown action still ran commands: %v", f.call)
	}
}

func TestChaosLinkDownUsesTheEndpointVeth(t *testing.T) {
	f := &fakeRunner{}
	res, err := testCollector(f).Chaos(context.Background(),
		ChaosRequest{Action: "link-down", Endpoint: "rdma-b"})
	if err != nil {
		t.Fatalf("link-down: %v", err)
	}
	if !res.Applied {
		t.Error("result should be marked applied")
	}
	// link-up is the inverse, so this one is recoverable without a rebuild.
	if !res.Recoverable {
		t.Error("link-down should be recoverable via link-up")
	}
	want := "ip link set rxe-veth-b down"
	if len(f.call) != 1 || f.call[0] != want {
		t.Errorf("ran %v, want [%q]", f.call, want)
	}
}

func TestChaosKillDeviceIsNotRecoverable(t *testing.T) {
	// Deleting the rxe device needs a full rdma-lab-up to undo. The UI
	// relies on this flag to warn before firing.
	f := &fakeRunner{}
	res, err := testCollector(f).Chaos(context.Background(),
		ChaosRequest{Action: "kill-device", Endpoint: "rdma-c"})
	if err != nil {
		t.Fatalf("kill-device: %v", err)
	}
	if res.Recoverable {
		t.Error("kill-device must not be reported as recoverable")
	}
	want := "rdma link del rxe_c"
	if len(f.call) != 1 || f.call[0] != want {
		t.Errorf("ran %v, want [%q]", f.call, want)
	}
}

func TestChaosPropagatesCommandFailure(t *testing.T) {
	f := &fakeRunner{err: map[string]error{
		"docker kill rdma-b": errors.New("no such container"),
	}}
	_, err := testCollector(f).Chaos(context.Background(),
		ChaosRequest{Action: "kill-container", Endpoint: "rdma-b"})
	if err == nil {
		t.Fatal("expected the docker failure to surface")
	}
}

func TestChaosRejectsUnknownEndpoint(t *testing.T) {
	f := &fakeRunner{}
	_, err := testCollector(f).Chaos(context.Background(),
		ChaosRequest{Action: "link-down", Endpoint: "rdma-zzz"})
	if err == nil {
		t.Fatal("expected an error for an unknown endpoint")
	}
	if len(f.call) != 0 {
		t.Errorf("unknown endpoint still ran commands: %v", f.call)
	}
}
