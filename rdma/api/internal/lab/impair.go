package lab

import (
	"context"
	"fmt"
	"strconv"
	"sync"
	"time"
)

// ImpairRequest applies netem to one endpoint's veth, or to all of them when
// Endpoint is empty.
//
// Kinds mirror rdma-lab-impair: loss, delay, reorder, rate, clear.
type ImpairRequest struct {
	Kind           string  `json:"kind"`     // loss | delay | reorder | rate | clear
	Endpoint       string  `json:"endpoint"` // "" = every endpoint
	LossPct        float64 `json:"lossPct"`
	DelayMs        float64 `json:"delayMs"`
	JitterMs       float64 `json:"jitterMs"`
	ReorderPct     float64 `json:"reorderPct"`
	CorrelationPct float64 `json:"correlationPct"`
	Rate           string  `json:"rate"` // e.g. "100mbit"
}

// netemArgs turns a request into the tc arguments after `root`.
//
// The impairment is what makes RDMA's failure mode visible: RC queue pairs
// retransmit, but the retry count is bounded, so past a few percent loss you
// do not get gradual slowdown — you get completion status 12 (retry
// exceeded) and a dead queue pair.
func (r ImpairRequest) netemArgs() ([]string, error) {
	f := func(v float64) string { return strconv.FormatFloat(v, 'g', -1, 64) }
	switch r.Kind {
	case "loss":
		if r.LossPct <= 0 {
			return nil, fmt.Errorf("loss requires lossPct > 0")
		}
		return []string{"netem", "loss", f(r.LossPct) + "%"}, nil
	case "delay":
		if r.DelayMs <= 0 {
			return nil, fmt.Errorf("delay requires delayMs > 0")
		}
		args := []string{"netem", "delay", f(r.DelayMs) + "ms"}
		if r.JitterMs > 0 {
			args = append(args, f(r.JitterMs)+"ms", "distribution", "normal")
		}
		return args, nil
	case "reorder":
		if r.ReorderPct <= 0 {
			return nil, fmt.Errorf("reorder requires reorderPct > 0")
		}
		corr := r.CorrelationPct
		if corr <= 0 {
			corr = 50
		}
		// netem needs a delay for reordering to mean anything.
		return []string{"netem", "delay", "10ms", "reorder", f(r.ReorderPct) + "%", f(corr) + "%"}, nil
	case "rate":
		if r.Rate == "" {
			return nil, fmt.Errorf("rate requires a rate, e.g. 100mbit")
		}
		return []string{"netem", "rate", r.Rate}, nil
	default:
		return nil, fmt.Errorf("unknown impairment kind %q", r.Kind)
	}
}

// Impair applies or clears impairment and returns the endpoints it touched.
func (c *Collector) Impair(ctx context.Context, req ImpairRequest) ([]string, error) {
	targets, err := c.impairTargets(req.Endpoint)
	if err != nil {
		return nil, err
	}

	if req.Kind == "clear" {
		for _, ep := range targets {
			// Deleting a non-existent qdisc is an error; a clean link is
			// the desired end state either way, so the error is ignored.
			c.Runner.Run(ctx, "tc", "qdisc", "del", "dev", ep.Veth, "root")
		}
		return names(targets), nil
	}

	args, err := req.netemArgs()
	if err != nil {
		return nil, err
	}
	for _, ep := range targets {
		c.Runner.Run(ctx, "tc", "qdisc", "del", "dev", ep.Veth, "root")
		full := append([]string{"qdisc", "add", "dev", ep.Veth, "root"}, args...)
		if _, err := c.Runner.Run(ctx, "tc", full...); err != nil {
			return nil, fmt.Errorf("applying to %s: %w", ep.Veth, err)
		}
	}
	return names(targets), nil
}

func (c *Collector) impairTargets(name string) ([]Endpoint, error) {
	eps := c.Cfg.Expected()
	if name == "" {
		return eps, nil
	}
	for _, e := range eps {
		if e.Name == name || e.Veth == name {
			return []Endpoint{e}, nil
		}
	}
	return nil, fmt.Errorf("unknown endpoint %q", name)
}

func names(eps []Endpoint) []string {
	out := make([]string, len(eps))
	for i, e := range eps {
		out[i] = e.Name
	}
	return out
}

// ── incast ──────────────────────────────────────────────────────────────────

// IncastRequest runs every other endpoint against one receiver at once.
type IncastRequest struct {
	Receiver string `json:"receiver"`
	Duration int    `json:"duration"` // seconds
}

// IncastResult is the per-sender breakdown plus the aggregate.
type IncastResult struct {
	Receiver  string         `json:"receiver"`
	Duration  int            `json:"duration"`
	Senders   []IncastSender `json:"senders"`
	TotalGbps float64        `json:"totalGbps"`
	StartedAt string         `json:"startedAt"`
	Err       string         `json:"err,omitempty"`
}

// IncastSender is one sender's share of the receiver's bandwidth.
type IncastSender struct {
	Name        string  `json:"name"`
	BWGbps      float64 `json:"bwGbps"`
	MsgRateMpps float64 `json:"msgRateMpps"`
	Raw         string  `json:"raw"`
	Err         string  `json:"err,omitempty"`
}

// Incast runs N senders against one receiver simultaneously.
//
// This is the pattern that breaks real fabrics: senders converge on one
// receiver and the last-hop buffer fills. Real RoCE answers with PFC/DCQCN;
// SoftRoCE has neither, so what shows up here is the shape of the problem —
// aggregate bandwidth split among senders — not a faithful hardware model.
func (c *Collector) Incast(ctx context.Context, req IncastRequest, onLine func(string)) (*IncastResult, error) {
	eps := c.Cfg.Expected()
	recv, err := findEndpoint(eps, req.Receiver, eps[0].Name)
	if err != nil {
		return nil, err
	}
	dur := req.Duration
	if dur <= 0 {
		dur = 10
	}

	var senders []Endpoint
	for _, e := range eps {
		if e.Name != recv.Name {
			senders = append(senders, e)
		}
	}
	if len(senders) == 0 {
		return nil, fmt.Errorf("no senders available")
	}

	res := &IncastResult{Receiver: recv.Name, Duration: dur, StartedAt: nowRFC3339()}
	c.killStalePerftest(ctx, eps)

	// One server per sender, each on its own port, so the sends are
	// genuinely concurrent rather than queued behind a single queue pair.
	port := 18515
	ports := map[string]int{}
	for _, s := range senders {
		ports[s.Name] = port
		c.Runner.Run(ctx, "docker", "exec", "-d", recv.Name, "ib_send_bw",
			"-d", recv.RxeDev, "-x", "1", "-p", strconv.Itoa(port),
			"-D", strconv.Itoa(dur), "--report_gbits")
		port++
	}
	defer c.cleanupBench(ctx, eps)

	c.settle(ctx, 2*time.Second)

	results := make([]IncastSender, len(senders))

	// Senders run concurrently, so onLine would be called from several
	// goroutines at once. Serialising it here means every caller gets a
	// callback safe to write to a single writer -- the CLI's stderr, or
	// the SSE stream -- rather than each having to add its own lock.
	var emitMu sync.Mutex
	emit := func(format string, args ...any) {
		if onLine == nil {
			return
		}
		emitMu.Lock()
		defer emitMu.Unlock()
		onLine(fmt.Sprintf(format, args...))
	}

	var wg sync.WaitGroup
	for i, s := range senders {
		wg.Add(1)
		go func(i int, s Endpoint) {
			defer wg.Done()
			out, err := c.stream(ctx, nil, "docker", "exec", s.Name, "ib_send_bw",
				"-d", s.RxeDev, "-x", "1", "-p", strconv.Itoa(ports[s.Name]),
				"-D", strconv.Itoa(dur), "--report_gbits", recv.IP)
			r := IncastSender{Name: s.Name, Raw: out}
			if err != nil {
				r.Err = err.Error()
			}
			var br BenchResult
			parseBench(&br, out, false)
			if r.Err == "" {
				r.Err = measurementError(&br, false)
			}
			r.BWGbps, r.MsgRateMpps = br.BWAvgGbps, br.MsgRateMpps
			results[i] = r
			emit("%s: %.2f Gb/s", s.Name, r.BWGbps)
		}(i, s)
	}
	wg.Wait()

	res.Senders = results
	for _, r := range results {
		res.TotalGbps += r.BWGbps
	}
	return res, nil
}
