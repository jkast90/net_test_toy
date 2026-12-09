package lab

import (
	"context"
	"fmt"
	"regexp"
	"strconv"
	"strings"
	"time"
)

// BenchMode is one perftest verb. The one-sided modes (write/read) are the
// interesting ones: the receiving side posts no work request and its CPU
// never sees the transfer.
type BenchMode string

const (
	ModeSend     BenchMode = "send"
	ModeWrite    BenchMode = "write"
	ModeRead     BenchMode = "read"
	ModeSendLat  BenchMode = "send-lat"
	ModeWriteLat BenchMode = "write-lat"
	ModeReadLat  BenchMode = "read-lat"
	ModeAtomic   BenchMode = "atomic"
)

// benchTools maps a mode to its perftest binary. Kept here rather than
// shelling out to rdma-lab-bench so the agent can stream and parse the
// output directly instead of scraping a wrapper script.
var benchTools = map[BenchMode]string{
	ModeSend: "ib_send_bw", ModeWrite: "ib_write_bw", ModeRead: "ib_read_bw",
	ModeSendLat: "ib_send_lat", ModeWriteLat: "ib_write_lat", ModeReadLat: "ib_read_lat",
	ModeAtomic: "ib_atomic_bw",
}

func (m BenchMode) Tool() (string, bool) { t, ok := benchTools[m]; return t, ok }

// IsLatency reports whether the mode measures latency rather than bandwidth.
// The two produce different result columns, so the UI needs to know which.
func (m BenchMode) IsLatency() bool { return strings.HasSuffix(string(m), "-lat") }

// BenchRequest asks for one benchmark run between two endpoints.
type BenchRequest struct {
	Mode     BenchMode `json:"mode"`
	Server   string    `json:"server"`   // endpoint name; defaults to the first
	Client   string    `json:"client"`   // endpoint name; defaults to the second
	Duration int       `json:"duration"` // seconds; 0 = perftest default (iteration-based)
	MsgSize  int       `json:"msgSize"`  // bytes; 0 = perftest default

	// ExtraArgs are passed through to both the server and the client, for
	// perftest flags the request does not model directly. Tune uses this
	// to sweep -q/-t/-I; the HTTP layer does not expose it, so untrusted
	// input never reaches the command line.
	ExtraArgs []string `json:"-"`
}

// BenchResult is the parsed summary of a run, plus the raw output so the UI
// can show exactly what perftest printed.
type BenchResult struct {
	Mode       BenchMode `json:"mode"`
	Server     string    `json:"server"`
	Client     string    `json:"client"`
	Tool       string    `json:"tool"`
	MsgBytes   int       `json:"msgBytes,omitempty"`
	Iterations int       `json:"iterations,omitempty"`

	// Bandwidth modes.
	BWPeakGbps  float64 `json:"bwPeakGbps,omitempty"`
	BWAvgGbps   float64 `json:"bwAvgGbps,omitempty"`
	MsgRateMpps float64 `json:"msgRateMpps,omitempty"`

	// Latency modes, microseconds.
	LatMinUs     float64 `json:"latMinUs,omitempty"`
	LatMaxUs     float64 `json:"latMaxUs,omitempty"`
	LatTypicalUs float64 `json:"latTypicalUs,omitempty"`
	LatAvgUs     float64 `json:"latAvgUs,omitempty"`
	LatStdevUs   float64 `json:"latStdevUs,omitempty"`
	LatP99Us     float64 `json:"latP99Us,omitempty"`
	// p99.9 is the number that actually moves under impairment; the
	// average can stay flat while this grows by an order of magnitude.
	LatP999Us float64 `json:"latP999Us,omitempty"`

	// CPU is what the run cost. On SoftRoCE the transport runs in software
	// on these same cores, so a throughput figure without it is only half
	// the result -- and it is what explains the queue-pair sweep getting
	// slower with more QPs.
	CPU *CPUUsage `json:"cpu,omitempty"`

	Raw        string `json:"raw"`
	DurationMs int64  `json:"durationMs"`
	StartedAt  string `json:"startedAt"`
	Err        string `json:"err,omitempty"`
}

// Bench runs one benchmark. onLine, if non-nil, receives each line of output
// as it is produced so the UI can stream a run in progress.
//
// The server is started detached and killed afterwards; a stale perftest
// server holding port 18515 silently throttles the next run rather than
// failing, so every run clears leftovers first.
func (c *Collector) Bench(ctx context.Context, req BenchRequest, onLine func(string)) (*BenchResult, error) {
	tool, ok := req.Mode.Tool()
	if !ok {
		return nil, fmt.Errorf("unknown benchmark mode %q", req.Mode)
	}
	eps := c.Cfg.Expected()
	if len(eps) < 2 {
		return nil, fmt.Errorf("need at least 2 endpoints, have %d", len(eps))
	}
	server, err := findEndpoint(eps, req.Server, eps[0].Name)
	if err != nil {
		return nil, err
	}
	client, err := findEndpoint(eps, req.Client, eps[1].Name)
	if err != nil {
		return nil, err
	}
	if server.Name == client.Name {
		return nil, fmt.Errorf("server and client must differ (both %q)", server.Name)
	}

	res := &BenchResult{
		Mode: req.Mode, Server: server.Name, Client: client.Name,
		Tool: tool, StartedAt: time.Now().UTC().Format(time.RFC3339),
	}
	start := time.Now()

	c.killStalePerftest(ctx, eps)

	args := req.perftestArgs()

	if _, err := c.Runner.Run(ctx, "docker", dockerExecArgs(server, tool, true, args, "")...); err != nil {
		res.Err = fmt.Sprintf("starting server: %v", err)
		return res, nil
	}
	defer c.cleanupBench(ctx, eps)

	// Give the server a moment to bind before the client connects.
	c.settle(ctx, 2*time.Second)
	if err := ctx.Err(); err != nil {
		return res, err
	}

	// Sample CPU either side of the client run only: the setup and the
	// settle delay above would otherwise dilute the measurement.
	cpuBefore, haveCPU := c.readCPUSample()

	out, runErr := c.stream(ctx, onLine, "docker",
		dockerExecArgs(client, tool, false, args, server.IP)...)

	cpuAfter, haveAfter := c.readCPUSample()
	res.Raw = out
	res.DurationMs = time.Since(start).Milliseconds()
	if runErr != nil {
		res.Err = runErr.Error()
	}
	parseBench(res, out, req.Mode.IsLatency())
	if res.Err == "" {
		res.Err = measurementError(res, req.Mode.IsLatency())
	}

	// After parseBench, so BWAvgGbps is populated: Gb/s per core is the
	// point of collecting this, and computing it earlier silently yields 0.
	if haveCPU && haveAfter {
		u := cpuUsageBetween(cpuBefore, cpuAfter, c.numCores(ctx), res.BWAvgGbps)
		res.CPU = &u
	}
	return res, nil
}

// perftestArgs turns a request into the perftest flags shared by both ends
// of a run. Pure, so the flag logic can be tested without starting anything.
//
// Both sides must be given identical flags: perftest negotiates over its own
// TCP channel first and refuses a run whose parameters disagree.
func (req BenchRequest) perftestArgs() []string {
	// -x 1 selects the RoCEv2 IPv4 GID. Index 0 is link-local IPv6 and does
	// not route here — using it makes the connection hang with no error.
	args := []string{"-x", "1", "-p", "18515"}
	if !req.Mode.IsLatency() {
		// The latency tools have no such flag and reject it.
		args = append(args, "--report_gbits")
	}
	if req.Duration > 0 {
		args = append(args, "-D", strconv.Itoa(req.Duration))
	}
	if req.MsgSize > 0 {
		args = append(args, "-s", strconv.Itoa(req.MsgSize))
	}
	return append(args, req.ExtraArgs...)
}

// dockerExecArgs builds the `docker exec` command line that runs a perftest
// tool on one endpoint.
//
// detach is true for the server, which must be backgrounded so the client
// can follow; peerIP is empty for the server (it listens) and set for the
// client (it connects). Pure, so the argument order — which is easy to get
// subtly wrong and produces confusing perftest errors — is testable.
func dockerExecArgs(ep Endpoint, tool string, detach bool, args []string, peerIP string) []string {
	out := []string{"exec"}
	if detach {
		out = append(out, "-d")
	}
	out = append(out, ep.Name, tool, "-d", ep.RxeDev)
	out = append(out, args...)
	if peerIP != "" {
		// perftest takes the peer address as a positional argument, and it
		// must come last.
		out = append(out, peerIP)
	}
	return out
}

func findEndpoint(eps []Endpoint, name, fallback string) (Endpoint, error) {
	if name == "" {
		name = fallback
	}
	for _, e := range eps {
		if e.Name == name {
			return e, nil
		}
	}
	return Endpoint{}, fmt.Errorf("unknown endpoint %q", name)
}

// killStalePerftest clears leftover servers on every endpoint. It kills any
// benchmark-port process, across verbs, while preserving continuous load.
const benchProcessPattern = `^([^ ]*/)?ib_(send|write|read|atomic)_(bw|lat) .* -p 18[0-9]{3}( |$)`
const loadProcessPattern = `^([^ ]*/)?ib_(send|write|read|atomic)_bw .* -p 19[0-9]{3}( |$)`

func (c *Collector) killStalePerftest(ctx context.Context, eps []Endpoint) {
	for _, e := range eps {
		c.Runner.Run(ctx, "docker", "exec", e.Name, "pkill", "-9", "-f", benchProcessPattern)
	}
	c.settle(ctx, time.Second)
}

// stream sends a command's output to onLine as it arrives.
//
// A Runner that implements StreamRunner does this incrementally. Any other
// Runner -- a fake in a test, for instance -- goes through Run, and the
// lines are delivered together once the command has finished.
func (c *Collector) stream(ctx context.Context, onLine func(string), name string, args ...string) (string, error) {
	if sr, ok := c.Runner.(StreamRunner); ok {
		return sr.Stream(ctx, onLine, name, args...)
	}

	out, err := c.Runner.Run(ctx, name, args...)
	text := string(out)
	if onLine != nil {
		for _, line := range strings.Split(strings.TrimRight(text, "\n"), "\n") {
			if line != "" {
				onLine(line)
			}
		}
	}
	return text, err
}

// perftest's summary line is the one row of pure numbers: message size,
// iterations, then the measurement columns.
var reSummary = regexp.MustCompile(`^\s*(\d+)\s+(\d+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)`)

// parseBench extracts the summary row. Bandwidth and latency tools share a
// layout up to the third column and diverge after it:
//
//	bw:  bytes iters peak_BW avg_BW  msg_rate
//	lat: bytes iters t_min   t_max   t_typical  ... t_99%
func parseBench(res *BenchResult, out string, latency bool) {
	for _, line := range strings.Split(out, "\n") {
		m := reSummary.FindStringSubmatch(line)
		if m == nil {
			continue
		}
		res.MsgBytes, _ = strconv.Atoi(m[1])
		res.Iterations, _ = strconv.Atoi(m[2])
		a, _ := strconv.ParseFloat(m[3], 64)
		b, _ := strconv.ParseFloat(m[4], 64)
		d, _ := strconv.ParseFloat(m[5], 64)
		if latency {
			res.LatMinUs, res.LatMaxUs, res.LatTypicalUs = a, b, d
			// perftest's latency row is:
			//   bytes iters t_min t_max t_typical t_avg t_stdev p99 p99.9
			// Averages hide exactly what matters here: under 0.1% loss the
			// median barely moves while p99.9 explodes, because an RC queue
			// pair retransmits rather than degrading smoothly.
			if f := strings.Fields(line); len(f) >= 9 {
				res.LatAvgUs, _ = strconv.ParseFloat(f[5], 64)
				res.LatStdevUs, _ = strconv.ParseFloat(f[6], 64)
				res.LatP99Us, _ = strconv.ParseFloat(f[7], 64)
				res.LatP999Us, _ = strconv.ParseFloat(f[8], 64)
			}
		} else {
			res.BWPeakGbps, res.BWAvgGbps, res.MsgRateMpps = a, b, d
		}
		// Keep scanning: the last summary row is the final one.
	}
}

// Clean both ends even after cancellation, with a bounded independent budget.
func (c *Collector) cleanupBench(ctx context.Context, eps []Endpoint) {
	cleanup, cancel := context.WithTimeout(context.WithoutCancel(ctx), 10*time.Second)
	defer cancel()
	c.killStalePerftest(cleanup, eps)
}

func measurementError(res *BenchResult, latency bool) string {
	if res.MsgBytes <= 0 || res.Iterations <= 0 || (!latency && res.BWAvgGbps <= 0) || (latency && res.LatTypicalUs <= 0) {
		return "perftest produced no completed measurement"
	}
	return ""
}
