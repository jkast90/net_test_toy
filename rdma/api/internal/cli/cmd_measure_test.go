package cli

import (
	"errors"
	"strings"
	"testing"
)

// benchLab answers the perftest invocations a run makes. The client's
// output is what gets parsed; the detached server produces nothing.
func benchLab(t *testing.T, clientOut string) *harness {
	t.Helper()
	h := newHarness(t).withEndpoints(4)
	h.runner.respond(clientOut, "docker", "exec", "rdma-b")
	return h
}

func TestBenchParsesBandwidthSummary(t *testing.T) {
	r := benchLab(t, fxBenchBW).run("bench", "-mode", "send").ok()

	// The summary row is the payload: 3.58 Gb/s average, 3.62 peak.
	r.contains("3.58", "3.62", "65536", "send")
}

func TestBenchParsesLatencySummary(t *testing.T) {
	r := benchLab(t, fxBenchLat).run("bench", "-mode", "send-lat").ok()

	// Latency modes report microseconds, and the columns mean something
	// different from the bandwidth layout despite sharing a prefix.
	r.contains("16.85", "18.20", "us")
	r.notContains("Gb/s")
}

func TestBenchPassesDurationAndSize(t *testing.T) {
	r := benchLab(t, fxBenchBW).
		run("bench", "-mode", "write", "-duration", "10", "-size", "4096").ok()

	// -D and -s must reach perftest, and the tool must match the mode.
	r.ranCommand("ib_write_bw", "-D", "10")
	r.ranCommand("ib_write_bw", "-s", "4096")
}

func TestBenchAlwaysPassesGIDIndexOne(t *testing.T) {
	r := benchLab(t, fxBenchBW).run("bench").ok()

	// -x 1 selects the RoCEv2 IPv4 GID. With index 0 the connection hangs
	// with no error at all, so this is not optional.
	r.ranCommand("ib_send_bw", "-x", "1")
}

func TestBenchClearsStalePerftestFirst(t *testing.T) {
	r := benchLab(t, fxBenchBW).run("bench").ok()

	// A stale server does not fail cleanly: it silently throttles the next
	// run to a fraction of its real throughput, which reads as a result
	// rather than an error. Every run must clear leftovers on EVERY
	// endpoint, not just the pair in use.
	for _, ep := range []string{"rdma-a", "rdma-b", "rdma-c", "rdma-d"} {
		r.ranCommand("docker", "exec", ep, "pkill")
	}
}

func TestBenchRejectsUnknownMode(t *testing.T) {
	newHarness(t).run("bench", "-mode", "nonsense").usageErr().errContains("unknown mode")
}

func TestBenchRejectsSameServerAndClient(t *testing.T) {
	newHarness(t).run("bench", "-server", "rdma-a", "-client", "rdma-a").
		failed().errContains("must differ")
}

func TestBenchRejectsUnknownEndpoint(t *testing.T) {
	newHarness(t).run("bench", "-server", "rdma-zzz").
		failed().errContains("unknown endpoint")
}

func TestBenchReportsFailedRun(t *testing.T) {
	h := newHarness(t).withEndpoints(4)
	// perftest could not connect. It exits nonzero, and the CLI must
	// surface that as a failure rather than reporting 0.00 Gb/s as if it
	// were a measurement.
	h.runner.fail(errors.New("exit status 1"), "docker", "exec", "rdma-b", "ib_send_bw")

	h.run("bench").failed().errContains("exit status 1")
}

func TestBenchJSONShape(t *testing.T) {
	r := benchLab(t, fxBenchBW).asJSON().run("bench", "-mode", "send").ok()
	v := r.json()

	if got := jsonField(t, v, "mode"); got != "send" {
		t.Errorf("mode = %v, want send", got)
	}
	if got := jsonField(t, v, "bwAvgGbps"); got != 3.58 {
		t.Errorf("bwAvgGbps = %v, want 3.58", got)
	}
	if got := jsonField(t, v, "tool"); got != "ib_send_bw" {
		t.Errorf("tool = %v, want ib_send_bw", got)
	}
}

func TestBenchStreamsToStderrNotStdout(t *testing.T) {
	r := benchLab(t, fxBenchBW).run("bench").ok()

	// Live output goes to stderr so that `rdma-lab bench > results` keeps
	// stdout clean for the summary.
	if !strings.Contains(r.Errout, "Send BW Test") {
		t.Errorf("expected live output on stderr, got:\n%s", r.Errout)
	}
}

// ── incast ──────────────────────────────────────────────────────────────────

func TestIncastRunsEverySenderAgainstReceiver(t *testing.T) {
	h := newHarness(t).withEndpoints(4)
	h.runner.respond(fxBenchBW, "docker", "exec")

	r := h.run("incast", "-receiver", "rdma-a", "-duration", "5").ok()

	// Three senders against one receiver, each on its own port so the
	// sends are genuinely concurrent rather than queued.
	r.contains("rdma-b", "rdma-c", "rdma-d", "TOTAL")
	r.notContains("rdma-a\t")
}

func TestIncastUsesDistinctPortsPerSender(t *testing.T) {
	h := newHarness(t).withEndpoints(4)
	h.runner.respond(fxBenchBW, "docker", "exec")

	h.run("incast", "-receiver", "rdma-a").ok()

	// One server per sender, on consecutive ports from 18515.
	for _, port := range []string{"18515", "18516", "18517"} {
		if !h.runner.ran("-p", port) {
			t.Errorf("expected a flow on port %s\n%s", port, strings.Join(h.runner.calls, "\n"))
		}
	}
}

func TestIncastComputesShare(t *testing.T) {
	h := newHarness(t).withEndpoints(3)
	h.runner.respond(fxBenchBW, "docker", "exec")

	r := h.run("incast", "-receiver", "rdma-a").ok()
	// Two senders reporting the same bandwidth should split 50/50, which
	// is the number that makes incast unfairness legible.
	r.contains("50%")
}

// ── tune ────────────────────────────────────────────────────────────────────

func TestTuneSweepsEveryValueOfKnob(t *testing.T) {
	h := newHarness(t).withEndpoints(2)
	h.runner.respond(fxBenchBW, "docker", "exec", "rdma-b")

	r := h.run("tune", "-knob", "qp", "-duration", "1").ok()

	// The qp sweep walks 1,2,4,8 -- one benchmark per point.
	r.contains("1", "2", "4", "8", "QP")
	for _, v := range []string{"1", "2", "4", "8"} {
		if !h.runner.ran("-q", v) {
			t.Errorf("expected a run with -q %s\n%s", v, strings.Join(h.runner.calls, "\n"))
		}
	}
}

func TestTuneSizeSweepUsesSizeFlagNotExtraArgs(t *testing.T) {
	h := newHarness(t).withEndpoints(2)
	h.runner.respond(fxBenchBW, "docker", "exec", "rdma-b")

	h.run("tune", "-knob", "size", "-duration", "1").ok()

	// The size sweep drives -s through MsgSize. Passing it via ExtraArgs
	// as well would put -s on the command line twice with different
	// values, and perftest takes the last one.
	for _, c := range h.runner.calls {
		if strings.Count(c, " -s ") > 1 {
			t.Errorf("-s appears twice in: %s", c)
		}
	}
	if !h.runner.ran("-s", "1048576") {
		t.Errorf("expected the sweep to reach 1MB")
	}
}

func TestTuneInlineSweepPinsSmallMessageSize(t *testing.T) {
	h := newHarness(t).withEndpoints(2)
	h.runner.respond(fxBenchBW, "docker", "exec", "rdma-b")

	h.run("tune", "-knob", "inline", "-duration", "1").ok()

	// Inline only helps small messages; at 1MB the flag would make no
	// difference and the curve would look flat for the wrong reason.
	if !h.runner.ran("-s", "256") {
		t.Errorf("inline sweep should pin a small -s\n%s", strings.Join(h.runner.calls, "\n"))
	}
}

func TestTuneRejectsLatencyMode(t *testing.T) {
	// A latency tool reports no bandwidth columns, so the curve would be
	// a column of zeros rather than an error.
	newHarness(t).withEndpoints(2).
		run("tune", "-knob", "qp", "-mode", "send-lat").
		failed().errContains("bandwidth mode")
}

func TestTuneRejectsUnknownKnob(t *testing.T) {
	newHarness(t).run("tune", "-knob", "nonsense").usageErr().errContains("unknown knob")
}

func TestTuneAllSweepsEveryKnob(t *testing.T) {
	h := newHarness(t).withEndpoints(2)
	h.runner.respond(fxBenchBW, "docker", "exec", "rdma-b")

	r := h.run("tune", "-knob", "all", "-duration", "1").ok()
	r.contains("QP", "SIZE", "DEPTH", "INLINE")
}

func TestTuneJSONShape(t *testing.T) {
	h := newHarness(t).withEndpoints(2).asJSON()
	h.runner.respond(fxBenchBW, "docker", "exec", "rdma-b")

	r := h.run("tune", "-knob", "qp", "-duration", "1").ok()
	v := r.json()

	if got := jsonField(t, v, "knob"); got != "qp" {
		t.Errorf("knob = %v, want qp", got)
	}
	if got := jsonField(t, v, "flag"); got != "-q" {
		t.Errorf("flag = %v, want -q", got)
	}
	if got := jsonField(t, v, "points", "0", "value"); got != float64(1) {
		t.Errorf("first point value = %v, want 1", got)
	}
}

func TestIncastCallbackIsSerialized(t *testing.T) {
	// Incast runs every sender concurrently. If onLine is called from
	// those goroutines without synchronisation, any caller writing to a
	// single writer races -- the CLI writing to stderr, and the HTTP
	// handler writing SSE events, both would. Run under -race to catch a
	// regression; the assertion below catches interleaving even without.
	h := newHarness(t).withEndpoints(8)
	h.runner.respond(fxBenchBW, "docker", "exec")

	r := h.run("incast", "-receiver", "rdma-a").ok()

	// Every sender should have produced exactly one intact progress line.
	for _, ep := range []string{"rdma-b", "rdma-c", "rdma-d", "rdma-e", "rdma-f", "rdma-g", "rdma-h"} {
		if n := strings.Count(r.Errout, ep+": "); n != 1 {
			t.Errorf("expected exactly one progress line for %s, got %d\n%s", ep, n, r.Errout)
		}
	}
}
