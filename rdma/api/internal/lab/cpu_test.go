package lab

import "testing"

func TestCPUUsageScalesByCoreCount(t *testing.T) {
	// /proc/stat aggregates every core, so a fully-busy 4-core box reads
	// 100% there. Reporting that as "100% CPU" would understate it by 4x;
	// the useful unit is cores consumed.
	before := CPUSample{Busy: 0, Total: 0}
	after := CPUSample{Busy: 400, Total: 400}

	u := cpuUsageBetween(before, after, 4, 0)
	if u.BusyPct != 400 {
		t.Errorf("BusyPct = %v, want 400 (4 cores fully busy)", u.BusyPct)
	}
}

func TestCPUUsageGbpsPerCore(t *testing.T) {
	// The headline efficiency number: 4 Gb/s costing half a core is
	// 8 Gb/s per core.
	before := CPUSample{Busy: 0, Total: 0}
	after := CPUSample{Busy: 50, Total: 400} // 12.5% of 4 cores = 0.5 core

	u := cpuUsageBetween(before, after, 4, 4.0)
	if u.BusyPct != 50 {
		t.Fatalf("BusyPct = %v, want 50", u.BusyPct)
	}
	if u.GbpsPerCore != 8.0 {
		t.Errorf("GbpsPerCore = %v, want 8", u.GbpsPerCore)
	}
}

func TestCPUUsageOmitsPerCoreWithoutThroughput(t *testing.T) {
	// A latency run has no Gb/s to attribute; reporting 0 would look like a
	// measurement rather than an absent one, so the field is omitempty.
	u := cpuUsageBetween(CPUSample{}, CPUSample{Busy: 50, Total: 400}, 4, 0)
	if u.GbpsPerCore != 0 {
		t.Errorf("GbpsPerCore = %v, want 0 when no throughput is given", u.GbpsPerCore)
	}
}

func TestCPUUsageHandlesNoElapsedTime(t *testing.T) {
	// Two samples with no jiffies between them would divide by zero.
	u := cpuUsageBetween(CPUSample{Total: 100}, CPUSample{Total: 100}, 4, 4.0)
	if u.BusyPct != 0 || u.GbpsPerCore != 0 {
		t.Errorf("got %+v, want zeroes when no time elapsed", u)
	}
}

func TestCPUUsageCountsContextSwitches(t *testing.T) {
	// A high switch rate against low throughput points at a shallow queue
	// depth: the pipeline drains between completions.
	u := cpuUsageBetween(
		CPUSample{Busy: 0, Total: 0, Procs: 1000},
		CPUSample{Busy: 100, Total: 400, Procs: 6529},
		4, 0)
	if u.CtxSwitches != 5529 {
		t.Errorf("CtxSwitches = %d, want 5529", u.CtxSwitches)
	}
}

func TestCPUUsageTracksSoftirqSeparately(t *testing.T) {
	// rxe runs much of its transport in softirq context, so a benchmark can
	// look cheap in user time while still burning a core here. Keeping it
	// separate is what makes that visible.
	u := cpuUsageBetween(
		CPUSample{Busy: 0, Total: 0, Softirq: 0},
		CPUSample{Busy: 200, Total: 400, Softirq: 100},
		4, 0)
	if u.SoftirqPct != 100 {
		t.Errorf("SoftirqPct = %v, want 100 (one core's worth)", u.SoftirqPct)
	}
	if u.BusyPct <= u.SoftirqPct {
		t.Errorf("busy (%v) should exceed softirq (%v)", u.BusyPct, u.SoftirqPct)
	}
}
