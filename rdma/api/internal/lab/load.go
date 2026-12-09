package lab

import (
	"context"
	"fmt"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"time"
)

// Continuous background traffic.
//
// Bench answers "how fast is this link right now". Load answers "what
// happens to traffic already in flight when the fabric changes underneath
// it", which is the more realistic question and the one that makes the
// impairment controls worth having in a live UI: start load, inject 1% loss,
// and watch throughput fall and the error counters climb in the same view.

// LoadTopology is how flows are arranged across the endpoints.
type LoadTopology string

const (
	// LoadPairwise pairs endpoints off: a<-b, c<-d, ... Every endpoint is
	// busy and the flows are independent.
	LoadPairwise LoadTopology = "pairwise"
	// LoadIncast points every other endpoint at the first one. Combined
	// with the unfairness Incast already shows, this is the interesting
	// one to leave running while impairing a link.
	LoadIncast LoadTopology = "incast"
)

// LoadFlow is one server/client pair holding traffic open.
type LoadFlow struct {
	Client string `json:"client"`
	Server string `json:"server"`
	Port   int    `json:"port"`
	Tool   string `json:"tool"`

	// GbPerSec is derived from payload-direction packet deltas rather
	// than parsed from perftest: `ib_send_bw -D N` prints its summary only
	// when it finishes, so a long-running flow reports nothing until the
	// end. Counter deltas give a smooth series for free.
	GbPerSec float64 `json:"gbPerSec"`
}

// LoadState is what GET /api/load returns.
type LoadState struct {
	Running   bool         `json:"running"`
	Topology  LoadTopology `json:"topology,omitempty"`
	Mode      BenchMode    `json:"mode,omitempty"`
	Flows     []LoadFlow   `json:"flows,omitempty"`
	StartedAt string       `json:"startedAt,omitempty"`
	Error     string       `json:"error,omitempty"`
}

// LoadRequest starts traffic.
type LoadRequest struct {
	Topology LoadTopology `json:"topology"` // default pairwise
	Mode     BenchMode    `json:"mode"`     // send | write | read; default send
	MsgSize  int          `json:"msgSize"`  // bytes; 0 = perftest default
}

// loadState serializes mutations and retains the packet sampling baseline.
// Detached processes, rather than this record, determine active flows.
type loadState struct {
	mu        sync.Mutex
	operation sync.Mutex
	lastPkts  map[string]int64
	lastAt    time.Time
}

// loadDurationSec bounds each perftest process. It needs some duration, and
// a day is effectively "until stopped" for a lab session.
const loadDurationSec = 86400

// loadBasePort keeps load flows clear of the ports Bench and Incast use.
const loadBasePort = 19000

// StartLoad brings up continuous traffic, replacing anything already running.
func (c *Collector) StartLoad(ctx context.Context, req LoadRequest) (*LoadState, error) {
	c.load.operation.Lock()
	defer c.load.operation.Unlock()
	if c.Cfg.EndpointCount == 0 {
		c.Cfg = DefaultConfig()
	}
	mode := req.Mode
	if mode == "" {
		mode = ModeSend
	}
	tool, ok := mode.Tool()
	if !ok || mode.IsLatency() {
		return nil, fmt.Errorf("load needs a bandwidth mode (send|write|read), got %q", req.Mode)
	}
	topo := req.Topology
	if topo == "" {
		topo = LoadPairwise
	}

	eps := c.Cfg.Expected()
	if len(eps) < 2 {
		return nil, fmt.Errorf("need at least 2 endpoints, have %d", len(eps))
	}

	pairs, err := loadPairs(topo, eps)
	if err != nil {
		return nil, err
	}

	c.stopLoadProcesses(ctx, eps)
	port := loadBasePort
	for _, p := range pairs {
		server, client := p[0], p[1]
		if err := c.startFlow(ctx, tool, server, client, port, req.MsgSize); err != nil {
			c.cleanupLoad(ctx, eps)
			return nil, err
		}
		port++
	}

	c.load.mu.Lock()
	c.load.lastPkts = nil
	c.load.lastAt = time.Time{}
	c.load.mu.Unlock()
	c.settle(ctx, time.Second)
	st := c.LoadStatus(ctx)
	if st.Error != "" || len(st.Flows) != len(pairs) {
		c.cleanupLoad(ctx, eps)
		return nil, fmt.Errorf("load did not start all flows: %s", st.Error)
	}
	return st, nil
}

// startFlow launches one server/client pair, both detached.
func (c *Collector) startFlow(ctx context.Context, tool string, server, client Endpoint, port, msgSize int) error {
	// docker exec -d <container> <tool> -d <dev> ... [peer IP for the client]
	cmd := func(ep Endpoint, dev string, extra ...string) []string {
		a := []string{"exec", "-d", ep.Name, tool, "-d", dev,
			// -x 1 is the RoCEv2 IPv4 GID. Index 0 is link-local IPv6 and
			// does not route here; with it the connection hangs silently.
			"-x", "1",
			"-p", fmt.Sprint(port),
			"-D", fmt.Sprint(loadDurationSec),
			"--report_gbits",
		}
		if msgSize > 0 {
			a = append(a, "-s", fmt.Sprint(msgSize))
		}
		return append(a, extra...)
	}

	if _, err := c.Runner.Run(ctx, "docker", cmd(server, server.RxeDev)...); err != nil {
		return fmt.Errorf("start load server on %s: %w", server.Name, err)
	}

	// The server needs a moment to bind before the client connects.
	c.settle(ctx, time.Second)

	if _, err := c.Runner.Run(ctx, "docker", cmd(client, client.RxeDev, server.IP)...); err != nil {
		return fmt.Errorf("start load client on %s: %w", client.Name, err)
	}
	return nil
}

// StopLoad ends continuous load without touching benchmarks.
func (c *Collector) StopLoad(ctx context.Context) *LoadState {
	c.load.operation.Lock()
	defer c.load.operation.Unlock()
	ctx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 10*time.Second)
	defer cancel()
	if c.Cfg.EndpointCount == 0 {
		c.Cfg = DefaultConfig()
	}
	c.stopLoadProcesses(ctx, c.Cfg.Expected())

	c.load.mu.Lock()
	c.load.lastPkts = nil
	c.load.mu.Unlock()

	st := c.LoadStatus(ctx)
	if st.Running && st.Error == "" {
		st.Error = "load processes still running after stop"
	}
	return st
}

// stopLoadProcesses kills only the reserved load-port processes. Containers run with --init,
// so the killed processes are reaped rather than piling up as zombies that
// keep holding their ports.
func (c *Collector) stopLoadProcesses(ctx context.Context, eps []Endpoint) {
	for _, ep := range eps {
		_, _ = c.Runner.Run(ctx, "docker", "exec", ep.Name,
			"pkill", "-9", "-f", loadProcessPattern)
	}
}

// LoadStatus reports the current flows, deriving per-flow throughput from
// the clients' sent packets (received packets for READ) since the previous call.
func (c *Collector) LoadStatus(ctx context.Context) *LoadState {
	c.load.mu.Lock()
	defer c.load.mu.Unlock()

	st := c.discoverLoad(ctx)
	if !st.Running {
		c.load.lastPkts = nil
		return st
	}

	devByEndpoint := map[string]string{}
	for _, ep := range c.Cfg.Expected() {
		devByEndpoint[ep.Name] = ep.RxeDev
	}

	now := time.Now()
	cur := map[string]int64{}
	for _, f := range st.Flows {
		if vals, ok := c.readCounters(devByEndpoint[f.Client]); ok {
			counter := "sent_pkts"
			if f.Tool == "ib_read_bw" {
				counter = "rcvd_pkts"
			}
			cur[f.Client] = vals[counter]
		}
	}

	flows := make([]LoadFlow, len(st.Flows))
	copy(flows, st.Flows)

	if c.load.lastPkts != nil && !c.load.lastAt.IsZero() {
		fillFlowRates(flows, c.load.lastPkts, cur, now.Sub(c.load.lastAt).Seconds())
	}

	c.load.lastPkts = cur
	c.load.lastAt = now
	st.Flows = flows
	return st
}

// loadPairs decides which endpoints talk to which, as {server, client}.
//
// Pure, because the topology is the whole character of the traffic and is
// worth testing directly: pairwise gives independent flows that show a clean
// baseline, while incast deliberately converges every sender on one receiver
// so the contention is visible.
//
// An odd endpoint count leaves the last one idle under pairwise. That is
// intentional — a flow to itself would measure the loopback path rather than
// the fabric.
func loadPairs(topo LoadTopology, eps []Endpoint) ([][2]Endpoint, error) {
	if len(eps) < 2 {
		return nil, fmt.Errorf("need at least 2 endpoints, have %d", len(eps))
	}
	var pairs [][2]Endpoint
	switch topo {
	case LoadIncast:
		for _, e := range eps[1:] {
			pairs = append(pairs, [2]Endpoint{eps[0], e})
		}
	case LoadPairwise:
		for i := 0; i+1 < len(eps); i += 2 {
			pairs = append(pairs, [2]Endpoint{eps[i], eps[i+1]})
		}
	default:
		return nil, fmt.Errorf("unknown topology %q (want pairwise or incast)", topo)
	}
	return pairs, nil
}

// loadMTUBytes is the payload size assumed when turning a packet-count delta
// into a bit rate. rxe negotiates a 1024-byte path MTU here; the figure is
// good enough for a live indicator, and Bench reports the exact throughput
// when precision matters.
const loadMTUBytes = 1024

// fillFlowRates derives each flow's throughput from how far its client's
// sent_pkts counter moved, and writes it into flows.
//
// Extracted so the arithmetic is testable: perftest with a long -D prints
// nothing until it finishes, so counter deltas are the only way to get a
// live series, and getting the elapsed-time handling wrong yields plausible
// but wrong numbers rather than an obvious failure.
//
// A flow missing from either sample is left at zero rather than guessed:
// that happens when its device has just been deleted, and inventing a rate
// for a dead endpoint would be worse than showing none.
func fillFlowRates(flows []LoadFlow, prev, cur map[string]int64, elapsedSec float64) {
	if elapsedSec <= 0 {
		return
	}
	for i := range flows {
		was, hadPrev := prev[flows[i].Client]
		is, hasNow := cur[flows[i].Client]
		if !hadPrev || !hasNow {
			continue
		}
		// Counters are monotonic, but a device recreated between samples
		// restarts at zero and would read as a large negative delta.
		if is < was {
			continue
		}
		pps := float64(is-was) / elapsedSec
		flows[i].GbPerSec = pps * loadMTUBytes * 8 / 1e9
	}
}

// Runtime process discovery works after CLI exit and agent restart. Ports 19000+
// are reserved for load, while benchmarks use 18515+. Never infer idle from a
// failed read; callers must display Error as unavailable/partial state.
func (c *Collector) discoverLoad(ctx context.Context) *LoadState {
	st := &LoadState{}
	eps := c.Cfg.Expected()
	byIP := map[string]Endpoint{}
	for _, ep := range eps {
		byIP[ep.IP] = ep
	}
	type process struct {
		ep         Endpoint
		tool, peer string
		port, age  int
	}
	var processes []process
	for _, ep := range eps {
		out, err := c.Runner.Run(ctx, "docker", "exec", ep.Name, "ps", "-ww", "-eo", "etimes=,args=")
		if err != nil {
			st.Error = "cannot inspect load on " + ep.Name
			continue
		}
		for _, line := range strings.Split(string(out), "\n") {
			fields := strings.Fields(line)
			if len(fields) < 3 {
				continue
			}
			age, err := strconv.Atoi(fields[0])
			if err != nil {
				continue
			}
			tool := filepath.Base(fields[1])
			if tool != "ib_send_bw" && tool != "ib_write_bw" && tool != "ib_read_bw" && tool != "ib_atomic_bw" {
				continue
			}
			port, dev := 0, ""
			for i := 2; i+1 < len(fields); i++ {
				switch fields[i] {
				case "-p":
					port, _ = strconv.Atoi(fields[i+1])
				case "-d":
					dev = fields[i+1]
				}
			}
			if port < 19000 || port >= 20000 || dev != ep.RxeDev {
				continue
			}
			peer := ""
			if _, ok := byIP[fields[len(fields)-1]]; ok {
				peer = fields[len(fields)-1]
			}
			processes = append(processes, process{ep, tool, peer, port, age})
		}
	}
	st.Running = len(processes) > 0
	oldest := 0
	matched := 0
	for _, client := range processes {
		if client.peer == "" {
			continue
		}
		server := byIP[client.peer]
		found := false
		for _, p := range processes {
			if p.peer == "" && p.ep.Name == server.Name && p.port == client.port && p.tool == client.tool {
				found = true
				break
			}
		}
		if !found {
			st.Error = "load has an orphaned client; stop and restart load"
			continue
		}
		matched += 2
		st.Flows = append(st.Flows, LoadFlow{Client: client.ep.Name, Server: server.Name, Port: client.port, Tool: client.tool})
		if client.age > oldest {
			oldest = client.age
		}
	}
	if matched != len(processes) {
		st.Error = "load has incomplete flows; stop and restart load"
	}
	if len(st.Flows) > 0 {
		st.Mode = BenchMode(strings.TrimSuffix(strings.TrimPrefix(st.Flows[0].Tool, "ib_"), "_bw"))
		st.Topology = LoadPairwise
		if len(st.Flows) > 1 && st.Flows[0].Server == st.Flows[1].Server {
			st.Topology = LoadIncast
		}
		st.StartedAt = time.Now().Add(-time.Duration(oldest) * time.Second).UTC().Format(time.RFC3339)
	}
	return st
}

func (c *Collector) cleanupLoad(ctx context.Context, eps []Endpoint) {
	cleanup, cancel := context.WithTimeout(context.WithoutCancel(ctx), 10*time.Second)
	defer cancel()
	c.stopLoadProcesses(cleanup, eps)
}
