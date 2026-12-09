package lab

import (
	"context"
	"errors"
	"github.com/jeremykast/rdma-lab/api/internal/testutil"
	"os"
	"path/filepath"
	"regexp"
	"testing"
	"time"
)

func TestLoadSurvivesBenchAndCollectorRestart(t *testing.T) {
	ctx := context.Background()
	runner := &testutil.Processes{Base: &fakeRunner{}}
	cfg := DefaultConfig()
	c := &Collector{Runner: runner, Cfg: cfg, NoSettle: true, SysfsRoot: t.TempDir()}
	st, err := c.StartLoad(ctx, LoadRequest{})
	if err != nil || !st.Running || len(st.Flows) != 2 {
		t.Fatalf("load start: %+v %v", st, err)
	}
	if _, err := c.Bench(ctx, BenchRequest{Mode: ModeSend}, nil); err != nil {
		t.Fatal(err)
	}
	fresh := &Collector{Runner: runner, Cfg: cfg, NoSettle: true, SysfsRoot: t.TempDir()}
	st = fresh.LoadStatus(ctx)
	if !st.Running || len(st.Flows) != 2 || st.Error != "" {
		t.Fatalf("load lost after bench/restart: %+v", st)
	}
	if st = fresh.StopLoad(ctx); st.Running || st.Error != "" {
		t.Fatalf("load stop: %+v", st)
	}
}
func TestLoadCleanupPreservesBenchmarkProcesses(t *testing.T) {
	ctx := context.Background()
	runner := &testutil.Processes{}
	c := &Collector{Runner: runner, Cfg: DefaultConfig(), NoSettle: true, SysfsRoot: t.TempDir()}
	_, _ = runner.Run(ctx, "docker", "exec", "-d", "rdma-a", "ib_send_bw", "-d", "rxe_a", "-x", "1", "-p", "18515")
	if _, err := c.StartLoad(ctx, LoadRequest{}); err != nil {
		t.Fatal(err)
	}
	c.StopLoad(ctx)
	out, _ := runner.Run(ctx, "docker", "exec", "rdma-a", "ps", "-ww", "-eo", "etimes=,args=")
	if len(out) == 0 {
		t.Fatal("load cleanup killed benchmark")
	}
}
func TestProcessPatternsSeparatePorts(t *testing.T) {
	for _, tc := range []struct {
		cmd         string
		bench, load bool
	}{
		{"ib_send_bw -d rxe_a -x 1 -p 18515 --report_gbits", true, false},
		{"/usr/bin/ib_write_bw -d rxe_a -x 1 -p 19000 -D 86400", false, true},
		{"ib_send_bw -d rxe_a -x 1 -p 185150", false, false},
		{"sh -c ib_send_bw -d rxe_a -p 18515", false, false},
	} {
		if regexp.MustCompile(benchProcessPattern).MatchString(tc.cmd) != tc.bench || regexp.MustCompile(loadProcessPattern).MatchString(tc.cmd) != tc.load {
			t.Fatalf("incorrect cleanup classification: %s", tc.cmd)
		}
	}
}
func TestLoadDiscoveryReportsReadFailure(t *testing.T) {
	c := testCollector(&fakeRunner{err: map[string]error{"docker exec rdma-a ps -ww -eo etimes=,args=": errors.New("daemon unavailable")}})
	if st := c.LoadStatus(context.Background()); st.Error == "" {
		t.Fatal("inspection failure reported as idle")
	}
}
func TestFailedVerbsInspectionIsDegraded(t *testing.T) {
	c := testCollector(&fakeRunner{err: map[string]error{"docker exec rdma-a ibv_devinfo -d rxe_a": errors.New("Failed to open device")}})
	ep := &Endpoint{Name: "rdma-a", RxeDev: "rxe_a", LinkState: "ACTIVE", ContainerRunning: true, NetdevUP: true}
	ep.PortState, ep.ActiveMTU = c.portInfo(context.Background(), ep)
	if endpointHealth(ep) != HealthDegraded {
		t.Fatal("failed verbs open reported healthy")
	}
}

type cancelLoadRunner struct {
	processes testutil.Processes
	cancel    context.CancelFunc
}

func (r *cancelLoadRunner) Run(ctx context.Context, name string, args ...string) ([]byte, error) {
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	out, err := r.processes.Run(ctx, name, args...)
	if name == "docker" && len(args) > 3 && args[0] == "exec" && args[1] == "-d" && r.cancel != nil {
		r.cancel()
		r.cancel = nil
	}
	return out, err
}
func TestCancelledLoadStartCleansDetachedServer(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	runner := &cancelLoadRunner{cancel: cancel}
	c := &Collector{Runner: runner, Cfg: DefaultConfig(), NoSettle: true, SysfsRoot: t.TempDir()}
	if _, err := c.StartLoad(ctx, LoadRequest{}); err == nil {
		t.Fatal("cancelled start succeeded")
	}
	if st := c.LoadStatus(context.Background()); st.Running || st.Error != "" {
		t.Fatalf("cancel leaked load: %+v", st)
	}
}
func TestReadLoadSamplesReceivedPackets(t *testing.T) {
	ctx := context.Background()
	runner := &testutil.Processes{}
	for _, args := range [][]string{{"exec", "-d", "rdma-a", "ib_read_bw", "-d", "rxe_a", "-p", "19000"}, {"exec", "-d", "rdma-b", "ib_read_bw", "-d", "rxe_b", "-p", "19000", "10.55.0.1"}} {
		_, _ = runner.Run(ctx, "docker", args...)
	}
	root := t.TempDir()
	dir := filepath.Join(root, "class/infiniband/rxe_b/ports/1/hw_counters")
	if err := os.MkdirAll(dir, 0755); err != nil {
		t.Fatal(err)
	}
	for counter, value := range map[string]string{"sent_pkts": "1", "rcvd_pkts": "1000"} {
		if err := os.WriteFile(filepath.Join(dir, counter), []byte(value), 0644); err != nil {
			t.Fatal(err)
		}
	}
	c := &Collector{Runner: runner, Cfg: DefaultConfig(), NoSettle: true, SysfsRoot: root}
	c.LoadStatus(ctx)
	if got := c.load.lastPkts["rdma-b"]; got != 1000 {
		t.Fatalf("sampled %d packets; want received payload", got)
	}
}
func TestZeroWorkBenchmarkReturnsFailure(t *testing.T) {
	runner := &fakeRunner{out: map[string][]byte{"docker exec rdma-b ib_send_bw -d rxe_b -x 1 -p 18515 --report_gbits": []byte("65536 0 0.0 0.0 0.0\n")}}
	c := &Collector{Runner: runner, Cfg: DefaultConfig(), NoSettle: true}
	result, err := c.Bench(context.Background(), BenchRequest{Mode: ModeSend}, nil)
	if err != nil || result.Err == "" {
		t.Fatalf("zero work accepted: %+v %v", result, err)
	}
}
func TestStoppedRouterIsNotReportedStarting(t *testing.T) {
	c := testCollector(&fakeRunner{out: map[string][]byte{
		"docker images --format {{.Repository}}:{{.Tag}}": []byte("ceosimage:4.35.1F"),
		"docker inspect -f {{.State.Running}} ceos-rtr":   []byte("false\n"),
	}})
	st := c.Router(context.Background())
	if !st.Present || st.Running {
		t.Fatalf("stopped router state: %+v", st)
	}
}

type cancelStopRunner struct {
	processes testutil.Processes
	cancel    context.CancelFunc
}

func (r *cancelStopRunner) Run(ctx context.Context, name string, args ...string) ([]byte, error) {
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	out, err := r.processes.Run(ctx, name, args...)
	if len(args) > 2 && args[2] == "pkill" && r.cancel != nil {
		r.cancel()
		r.cancel = nil
	}
	return out, err
}
func TestCancelledStopCleansAllLoadFlows(t *testing.T) {
	runner := &cancelStopRunner{}
	c := &Collector{Runner: runner, Cfg: DefaultConfig(), NoSettle: true, SysfsRoot: t.TempDir()}
	if _, err := c.StartLoad(context.Background(), LoadRequest{}); err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	runner.cancel = cancel
	st := c.StopLoad(ctx)
	if ctx.Err() == nil {
		t.Fatal("cancellation was not exercised")
	}
	if st.Running || st.Error != "" {
		t.Fatalf("cancelled stop leaked processes: %+v", st)
	}
}

func TestStopQueuedBehindStartupGetsFreshCleanupDeadline(t *testing.T) {
	runner := &cancelStopRunner{}
	c := &Collector{Runner: runner, Cfg: DefaultConfig(), NoSettle: true, SysfsRoot: t.TempDir()}
	if _, err := c.StartLoad(context.Background(), LoadRequest{}); err != nil {
		t.Fatal(err)
	}
	// A supported large startup holds this same lock longer than the cleanup budget.
	c.load.operation.Lock()
	started := make(chan struct{})
	stopped := make(chan *LoadState, 1)
	go func() { close(started); stopped <- c.StopLoad(context.Background()) }()
	<-started
	time.Sleep(11 * time.Second)
	c.load.operation.Unlock()
	select {
	case st := <-stopped:
		if st.Running || st.Error != "" {
			t.Fatalf("queued stop failed to clean load: %+v", st)
		}
	case <-time.After(2 * time.Second):
		t.Fatal("stop did not finish after startup released lock")
	}
}
