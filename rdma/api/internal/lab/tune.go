package lab

import (
	"context"
	"fmt"
	"sort"
)

// Tuning sweeps explain why production RDMA configs look the way they do.
// Each knob has a visible knee, and the knee is the lesson: one queue pair
// cannot saturate a fast link, small messages are overhead-bound, and a
// shallow transmit queue drains between completions.
//
// A sweep is a loop over Bench with one flag varied, so it inherits Bench's
// stale-server cleanup and GID handling rather than re-implementing them.

// TuneKnob is one dimension to sweep.
type TuneKnob string

const (
	// KnobQP varies -q, the number of queue pairs. Completion processing
	// serialises per QP, so one is rarely enough to fill a fast link. This
	// is why NCCL and storage targets open several per peer.
	KnobQP TuneKnob = "qp"
	// KnobSize varies -s, the message size. The curve shows where a
	// workload stops being overhead-bound and starts being
	// bandwidth-bound, which decides whether batching is worth it.
	KnobSize TuneKnob = "size"
	// KnobDepth varies -t, the transmit queue depth. Too shallow and the
	// pipeline drains between completions; the knee is roughly the
	// bandwidth-delay product.
	KnobDepth TuneKnob = "depth"
	// KnobInline varies -I, inline data. The payload is written into the
	// work request itself, skipping a DMA read. Helps small messages only,
	// so this sweep is run at a small -s to make the effect visible.
	KnobInline TuneKnob = "inline"
)

// knobSpec is the flag a knob drives and the values to walk.
type knobSpec struct {
	flag   string
	values []int
	// msgSize pins -s for sweeps where the effect is only visible at a
	// particular size. Zero leaves it at the perftest default.
	msgSize int
	help    string
}

var knobSpecs = map[TuneKnob]knobSpec{
	KnobQP: {
		flag:   "-q",
		values: []int{1, 2, 4, 8},
		// On real hardware this curve rises: completion processing
		// serialises per QP, so more of them means more parallelism. On
		// SoftRoCE it gently DECLINES (measured 4.73 -> 4.47 Gb/s from 1
		// to 8 QPs) because rxe does the transport in software on the
		// same CPUs, so extra queue pairs add contention rather than
		// parallelism. Present it as a lab artefact, not a finding.
		help: "queue pairs: one QP cannot saturate a fast link " +
			"(inverted on SoftRoCE — rxe is CPU-bound, so more QPs contend)",
	},
	KnobSize: {
		flag:   "-s",
		values: []int{64, 256, 1024, 4096, 16384, 65536, 262144, 1048576},
		help:   "message size: where overhead-bound becomes bandwidth-bound",
	},
	KnobDepth: {
		flag:   "-t",
		values: []int{1, 2, 8, 32, 128},
		help:   "tx queue depth: too shallow and the pipeline drains",
	},
	KnobInline: {
		flag:   "-I",
		values: []int{0, 64, 256},
		// Inline only helps small messages, so hold the size small enough
		// for the effect to show. At 1MB the flag makes no difference and
		// the sweep would look flat for the wrong reason.
		msgSize: 256,
		// NOTE: on SoftRoCE this curve is flat no matter what. perftest
		// prints "Device not recognized to implement inline feature.
		// Disabling it" and reports Max inline data: 0[B] — rxe has no
		// inline support, so every point measures the same thing. The
		// sweep is kept because it is meaningful on real hardware, but a
		// UI should say so rather than present a flat line as a finding.
		help: "inline data: skips a DMA read, small messages only " +
			"(no effect on SoftRoCE — rxe does not implement inline)",
	},
}

// TuneKnobs describes the available sweeps, so a UI or CLI can list them
// with their explanations rather than hardcoding the copy.
func TuneKnobs() map[string]string {
	out := make(map[string]string, len(knobSpecs))
	for k, s := range knobSpecs {
		out[string(k)] = s.help
	}
	return out
}

// SweepPoint is one knob setting and what it measured.
type SweepPoint struct {
	Value    int     `json:"value"`
	GbPerSec float64 `json:"gbPerSec"`
	// Err records a point that failed without aborting the sweep: one bad
	// setting is worth reporting as a gap rather than losing the rest.
	Err string `json:"err,omitempty"`
}

// SweepResult is one knob's curve.
type SweepResult struct {
	Knob        TuneKnob     `json:"knob"`
	Flag        string       `json:"flag"`
	Mode        BenchMode    `json:"mode"`
	Points      []SweepPoint `json:"points"`
	Server      string       `json:"server"`
	Client      string       `json:"client"`
	CollectedAt string       `json:"collectedAt"`
}

// TuneRequest asks for one sweep.
type TuneRequest struct {
	Knob     TuneKnob  `json:"knob"`
	Mode     BenchMode `json:"mode"`     // bandwidth mode; default send
	Server   string    `json:"server"`   // defaults to the first endpoint
	Client   string    `json:"client"`   // defaults to the second
	Duration int       `json:"duration"` // seconds per point; default 5
}

// Tune sweeps one knob, running a benchmark per value.
//
// onPoint, if non-nil, is called as each point completes: a full sweep is
// several benchmarks and takes a while, so per-point progress matters more
// here than it does for a single run.
func (c *Collector) Tune(ctx context.Context, req TuneRequest, onPoint func(SweepPoint)) (*SweepResult, error) {
	spec, ok := knobSpecs[req.Knob]
	if !ok {
		return nil, fmt.Errorf("unknown tuning knob %q (want qp, size, depth or inline)", req.Knob)
	}

	mode := req.Mode
	if mode == "" {
		mode = ModeSend
	}
	// A latency tool reports no bandwidth columns, so the curve would be
	// empty. Reject it here rather than returning a sweep of zeros.
	if mode.IsLatency() {
		return nil, fmt.Errorf("tuning needs a bandwidth mode (send|write|read), got %q", mode)
	}
	if _, ok := mode.Tool(); !ok {
		return nil, fmt.Errorf("unknown benchmark mode %q", mode)
	}

	dur := req.Duration
	if dur <= 0 {
		dur = 5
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

	res := &SweepResult{
		Knob: req.Knob, Flag: spec.flag, Mode: mode,
		Server: server.Name, Client: client.Name,
		CollectedAt: nowRFC3339(),
	}

	for _, v := range spec.values {
		if err := ctx.Err(); err != nil {
			return res, err
		}

		br := BenchRequest{
			Mode: mode, Server: server.Name, Client: client.Name,
			Duration:  dur,
			MsgSize:   spec.msgSize,
			ExtraArgs: []string{spec.flag, fmt.Sprint(v)},
		}
		// The size sweep drives -s through the knob itself, so setting
		// MsgSize as well would pass -s twice with different values.
		if req.Knob == KnobSize {
			br.MsgSize = v
			br.ExtraArgs = nil
		}

		pt := SweepPoint{Value: v}
		out, err := c.Bench(ctx, br, nil)
		switch {
		case err != nil:
			pt.Err = err.Error()
		case out.Err != "":
			pt.Err = out.Err
		default:
			pt.GbPerSec = out.BWAvgGbps
		}
		res.Points = append(res.Points, pt)
		if onPoint != nil {
			onPoint(pt)
		}
	}

	sort.Slice(res.Points, func(i, j int) bool {
		return res.Points[i].Value < res.Points[j].Value
	})
	return res, nil
}
