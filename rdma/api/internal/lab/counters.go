package lab

import (
	"context"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"sync"
)

// Hardware counters are the mechanism behind everything the impairment
// controls do. Throughput dropping is the symptom; these say why.
//
// Measured on this lab with continuous load and 1% netem loss applied, over
// eight seconds: out_of_seq_request 0 -> 381 on the receiver, rcvd_seq_err
// 0 -> 374 on the sender, duplicate_request climbing throughout. On a clean
// fabric all three stay at zero.
//
// The files live in /sys/class/infiniband/<dev>/ports/1/hw_counters/, one
// integer per file. Note hw_counters and not counters: the latter is an
// InfiniBand-only path that rxe never creates, and reading it just returns
// ENOENT.

// counterNames is the subset worth serving, error counters first so a
// problem is visible without scrolling a wide table. rxe exposes a few more
// (ack_deferred, lifespan, rdma_sends/recvs) that are either always zero
// here or duplicate one of these.
var counterNames = []string{
	"retry_exceeded_err",
	"retry_rnr_exceeded_err",
	"rcvd_seq_err",
	"out_of_seq_request",
	"duplicate_request",
	"rcvd_rnr_err",
	"send_rnr_err",
	"send_err",
	"completer_retry_err",
	"link_downed",
	"sent_pkts",
	"rcvd_pkts",
}

// errorCounters are the ones whose movement means something went wrong.
// Packet counts moving is just traffic.
var errorCounters = map[string]bool{
	"retry_exceeded_err":     true,
	"retry_rnr_exceeded_err": true,
	"rcvd_seq_err":           true,
	"out_of_seq_request":     true,
	"duplicate_request":      true,
	"rcvd_rnr_err":           true,
	"send_rnr_err":           true,
	"send_err":               true,
	"completer_retry_err":    true,
	"link_downed":            true,
}

// CounterMeta describes one counter for the UI, so the meaning does not have
// to be duplicated in TypeScript.
type CounterMeta struct {
	Name    string `json:"name"`
	IsError bool   `json:"isError"`
	Help    string `json:"help"`
}

var counterHelp = map[string]string{
	"retry_exceeded_err":     "Queue pair gave up after exhausting its retry count. The QP goes to ERROR and does not recover on its own — the application must rebuild it. Must be 0 on a healthy fabric.",
	"retry_rnr_exceeded_err": "Gave up after repeated receiver-not-ready NAKs.",
	"rcvd_seq_err":           "A packet arrived with an unexpected sequence number: something was lost or reordered.",
	"out_of_seq_request":     "The responder saw a gap in the sequence space.",
	"duplicate_request":      "The peer retransmitted something already received. Climbs whenever retransmission is happening.",
	"rcvd_rnr_err":           "Receiver had no posted receive buffer. An application flow-control problem, not a network one.",
	"send_rnr_err":           "Send hit a receiver-not-ready condition.",
	"send_err":               "Transport error on the sending side.",
	"completer_retry_err":    "Transport retry error on the completer side.",
	"link_downed":            "The link went down. Distinguishes a path failure from packet loss.",
	"sent_pkts":              "Packets sent, for rate context.",
	"rcvd_pkts":              "Packets received, for rate context.",
}

// CounterMetadata returns the counter descriptions, for a UI that wants to
// explain what it is graphing.
func CounterMetadata() []CounterMeta {
	out := make([]CounterMeta, 0, len(counterNames))
	for _, n := range counterNames {
		out = append(out, CounterMeta{Name: n, IsError: errorCounters[n], Help: counterHelp[n]})
	}
	return out
}

// CounterSet is one device's counters at one instant.
type CounterSet struct {
	Endpoint string           `json:"endpoint"`
	Device   string           `json:"device"`
	Counters map[string]int64 `json:"counters"`

	// Deltas since the previous sample this collector served. Nil on the
	// first sample, and after a reset.
	Deltas map[string]int64 `json:"deltas,omitempty"`

	// ErrorsMoved is true when any error counter increased in this
	// interval, so the UI can flag a device without re-deriving which of
	// these names counts as an error.
	ErrorsMoved bool `json:"errorsMoved"`

	// Present is false when the device has no hw_counters directory,
	// meaning the rxe device is missing rather than merely idle.
	Present bool `json:"present"`
}

// CountersSnapshot is what GET /api/counters returns.
type CountersSnapshot struct {
	Devices     []CounterSet `json:"devices"`
	CollectedAt string       `json:"collectedAt"`

	// IntervalMs is the gap since the sample the deltas are measured
	// against. Zero when there is no previous sample.
	IntervalMs int64 `json:"intervalMs,omitempty"`
}

// counterBaseline remembers the previous sample so deltas can be served
// without the client tracking state. Guarded because the HTTP handler and
// any streaming loop can both reach it.
type counterBaseline struct {
	mu     sync.Mutex
	values map[string]map[string]int64 // device -> counter -> value
	takenA int64                       // unix milliseconds
}

// DefaultSysfsRoot is where the kernel exposes the counters in the VM.
// Collector.SysfsRoot overrides it, which is what lets these paths be
// pointed at a fixture directory under test.
const DefaultSysfsRoot = "/sys"

func (c *Collector) counterDir(dev string) string {
	root := c.SysfsRoot
	if root == "" {
		root = DefaultSysfsRoot
	}
	return filepath.Join(root, "class/infiniband", dev, "ports", "1", "hw_counters")
}

// readCounters reads one device's counter files. Reading sysfs directly
// rather than shelling out keeps this cheap enough to poll every second.
func (c *Collector) readCounters(dev string) (map[string]int64, bool) {
	dir := c.counterDir(dev)
	if _, err := os.Stat(dir); err != nil {
		return nil, false
	}
	out := make(map[string]int64, len(counterNames))
	for _, n := range counterNames {
		b, err := os.ReadFile(filepath.Join(dir, n))
		if err != nil {
			// A counter this kernel does not expose is simply absent;
			// that is not a reason to fail the whole read.
			continue
		}
		v, err := strconv.ParseInt(strings.TrimSpace(string(b)), 10, 64)
		if err != nil {
			continue
		}
		out[n] = v
	}
	return out, true
}

// Counters samples every endpoint's hardware counters, filling in deltas
// against the previous call.
func (c *Collector) Counters(ctx context.Context) *CountersSnapshot {
	if c.Cfg.EndpointCount == 0 {
		c.Cfg = DefaultConfig()
	}
	now := nowMillis()

	c.baseline.mu.Lock()
	defer c.baseline.mu.Unlock()

	snap := &CountersSnapshot{CollectedAt: nowRFC3339()}
	if c.baseline.values != nil && c.baseline.takenA > 0 {
		snap.IntervalMs = now - c.baseline.takenA
	}

	next := make(map[string]map[string]int64)
	for _, ep := range c.Cfg.Expected() {
		vals, present := c.readCounters(ep.RxeDev)
		set := CounterSet{
			Endpoint: ep.Name,
			Device:   ep.RxeDev,
			Counters: vals,
			Present:  present,
		}
		if !present {
			snap.Devices = append(snap.Devices, set)
			continue
		}
		next[ep.RxeDev] = vals

		if prev, ok := c.baseline.values[ep.RxeDev]; ok {
			set.Deltas, set.ErrorsMoved = counterDeltas(prev, vals)
		}
		snap.Devices = append(snap.Devices, set)
	}

	sort.Slice(snap.Devices, func(i, j int) bool {
		return snap.Devices[i].Endpoint < snap.Devices[j].Endpoint
	})

	c.baseline.values = next
	c.baseline.takenA = now
	return snap
}

// counterDeltas returns how far each counter moved between two samples, and
// whether any ERROR counter moved.
//
// Pure, because this is the number the UI actually charts: the raw values
// are cumulative over the device's lifetime and are far too large to plot,
// so a mistake here shows up as a plausible-looking wrong graph rather than
// an obvious failure.
//
// A counter that went backwards is reported as zero, not negative. That
// happens when the rxe device is recreated (rdma-lab-up) and its counters
// restart at zero; a large negative spike would read as a real event.
func counterDeltas(prev, cur map[string]int64) (map[string]int64, bool) {
	deltas := make(map[string]int64, len(cur))
	errorsMoved := false
	for name, now := range cur {
		was, seen := prev[name]
		if !seen || now < was {
			deltas[name] = 0
			continue
		}
		d := now - was
		deltas[name] = d
		if d > 0 && errorCounters[name] {
			errorsMoved = true
		}
	}
	return deltas, errorsMoved
}

// ResetCounters drops the baseline, so the next sample reports no deltas and
// subsequent ones measure from now. Counters themselves are cumulative for
// the lifetime of the rxe device and cannot be zeroed without recreating it.
func (c *Collector) ResetCounters() {
	c.baseline.mu.Lock()
	defer c.baseline.mu.Unlock()
	c.baseline.values = nil
	c.baseline.takenA = 0
}

// CounterNames returns the counters served, in display order: error
// counters first, so a problem is visible without scrolling a wide table.
func CounterNames() []string {
	out := make([]string, len(counterNames))
	copy(out, counterNames)
	return out
}

// IsErrorCounter reports whether movement in this counter means something
// went wrong. Packet counts moving is just traffic.
func IsErrorCounter(name string) bool { return errorCounters[name] }
