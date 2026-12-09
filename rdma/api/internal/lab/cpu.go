package lab

import (
	"context"
	"os"
	"strconv"
	"strings"
)

// CPU accounting for benchmarks.
//
// On SoftRoCE this is arguably more informative than the bandwidth number
// itself. rxe does the entire transport in software on the host CPUs, so a
// result is only meaningful alongside what it cost: measured here, a single
// ib_send_bw process sits at ~91% of a core while reporting ~4.3 Gb/s.
//
// It also explains results that otherwise look like bugs. The queue-pair
// sweep gets *slower* with more QPs (4.73 -> 4.47 Gb/s from 1 to 8), which
// inverts what real hardware does. With CPU in the picture the reason is
// obvious: the machine is already saturated, so additional queue pairs add
// contention rather than parallelism.
//
// The useful derived figure is Gb/s per core. Message-size sweeps show
// throughput rising while CPU-per-byte falls, which is the real argument
// for batching — and it is invisible if you only record bandwidth.

// CPUSample is a point-in-time reading of total CPU time, in jiffies.
type CPUSample struct {
	// Busy is everything except idle and iowait.
	Busy  uint64
	Total uint64
	// Softirq matters specifically for rxe: its transmit and receive paths
	// run largely in softirq context, so a benchmark that looks cheap in
	// user time can still be burning a core here.
	Softirq uint64
	Procs   uint64 // context switches, cumulative
}

// CPUUsage is the delta between two samples, as percentages.
type CPUUsage struct {
	// BusyPct is across all cores: 100% means one core fully saturated on
	// a 4-core box, not the whole machine.
	BusyPct    float64 `json:"busyPct"`
	SoftirqPct float64 `json:"softirqPct"`
	Cores      int     `json:"cores"`

	// CtxSwitches over the interval. A high rate with low throughput
	// usually means the queue depth is too shallow and the pipeline is
	// draining between completions.
	CtxSwitches uint64 `json:"ctxSwitches"`

	// GbpsPerCore is the headline efficiency number: throughput divided by
	// how many cores' worth of CPU it consumed. Zero when the caller had
	// no throughput figure to attribute.
	GbpsPerCore float64 `json:"gbpsPerCore,omitempty"`
}

// readCPUSample parses /proc/stat.
//
// Read directly rather than shelling out to top or mpstat: this is called
// either side of every benchmark, and a subprocess would add more jitter
// than the thing being measured.
func (c *Collector) readCPUSample() (CPUSample, bool) {
	root := c.ProcRoot
	if root == "" {
		root = DefaultProcRoot
	}
	b, err := os.ReadFile(root + "/stat")
	if err != nil {
		return CPUSample{}, false
	}

	var s CPUSample
	for _, line := range strings.Split(string(b), "\n") {
		f := strings.Fields(line)
		if len(f) == 0 {
			continue
		}
		switch f[0] {
		case "cpu":
			// user nice system idle iowait irq softirq steal ...
			if len(f) < 8 {
				continue
			}
			var idle uint64
			for i := 1; i < len(f); i++ {
				v, err := strconv.ParseUint(f[i], 10, 64)
				if err != nil {
					continue
				}
				s.Total += v
				switch i {
				case 4, 5: // idle, iowait
					idle += v
				case 7: // softirq
					s.Softirq = v
				}
			}
			s.Busy = s.Total - idle
		case "ctxt":
			if len(f) >= 2 {
				s.Procs, _ = strconv.ParseUint(f[1], 10, 64)
			}
		}
	}
	return s, s.Total > 0
}

// DefaultProcRoot is where /proc lives. Collector.ProcRoot overrides it so
// tests can supply a fake, the same way SysfsRoot does for counters.
const DefaultProcRoot = "/proc"

// cpuUsageBetween turns two samples into percentages.
//
// Pure, so the arithmetic is testable without a running benchmark: a
// mistake here yields a plausible-looking wrong number rather than an
// obvious failure.
func cpuUsageBetween(before, after CPUSample, cores int, gbps float64) CPUUsage {
	u := CPUUsage{Cores: cores}
	dTotal := after.Total - before.Total
	if dTotal == 0 {
		return u
	}
	dBusy := after.Busy - before.Busy
	dSoft := after.Softirq - before.Softirq

	// /proc/stat aggregates every core, so a fully-busy machine reads
	// 100%. Scale by core count to express "cores consumed", which is what
	// makes Gb/s per core meaningful.
	u.BusyPct = float64(dBusy) / float64(dTotal) * 100 * float64(cores)
	u.SoftirqPct = float64(dSoft) / float64(dTotal) * 100 * float64(cores)
	u.CtxSwitches = after.Procs - before.Procs

	if gbps > 0 && u.BusyPct > 0 {
		u.GbpsPerCore = gbps / (u.BusyPct / 100)
	}
	return u
}

// numCores reports how many CPUs the VM has.
func (c *Collector) numCores(ctx context.Context) int {
	out, err := c.Runner.Run(ctx, "nproc")
	if err != nil {
		return 1
	}
	n, err := strconv.Atoi(strings.TrimSpace(string(out)))
	if err != nil || n < 1 {
		return 1
	}
	return n
}
