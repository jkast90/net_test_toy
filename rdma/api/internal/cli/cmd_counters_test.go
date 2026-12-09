package cli

import (
	"strings"
	"testing"
)

// cleanCounters is a fabric with traffic flowing and nothing going wrong:
// packet counts up, every error counter at zero.
func cleanCounters() map[string]map[string]int64 {
	return map[string]map[string]int64{
		"rxe_a": {
			"sent_pkts": 100000, "rcvd_pkts": 98000,
			"retry_exceeded_err": 0, "rcvd_seq_err": 0,
			"out_of_seq_request": 0, "duplicate_request": 0,
			"send_err": 0, "rcvd_rnr_err": 0,
		},
		"rxe_b": {
			"sent_pkts": 98000, "rcvd_pkts": 100000,
			"retry_exceeded_err": 0, "rcvd_seq_err": 0,
			"out_of_seq_request": 0, "duplicate_request": 0,
			"send_err": 0, "rcvd_rnr_err": 0,
		},
	}
}

func TestCountersShowsErrorCountersEvenWhenZero(t *testing.T) {
	r := newHarness(t).withEndpoints(2).
		withCounters(cleanCounters()).
		run("counters").ok()

	// Error counters are always shown, because "still zero" is the
	// reassuring answer and hiding it would be misleading.
	r.contains("retry_exceeded_err", "rcvd_seq_err", "sent_pkts")
}

func TestCountersHidesZeroNonErrorsUnlessAll(t *testing.T) {
	vals := cleanCounters()
	// A non-error counter sitting at zero: noise by default, shown by -all.
	vals["rxe_a"]["rcvd_pkts"] = 0
	vals["rxe_b"]["rcvd_pkts"] = 0

	r := newHarness(t).withEndpoints(2).withCounters(vals).run("counters").ok()
	if strings.Contains(r.Out, "rcvd_pkts") {
		t.Errorf("a zero non-error counter should be hidden by default\n%s", r.Out)
	}

	r2 := newHarness(t).withEndpoints(2).withCounters(vals).run("counters", "-all").ok()
	r2.contains("rcvd_pkts")
}

func TestCountersFlagsMovingErrorCounters(t *testing.T) {
	vals := cleanCounters()
	// The signature of ~1% loss: sequence errors and retransmissions.
	vals["rxe_a"]["rcvd_seq_err"] = 374
	vals["rxe_a"]["out_of_seq_request"] = 381
	vals["rxe_a"]["duplicate_request"] = 362

	r := newHarness(t).withEndpoints(2).withCounters(vals).run("counters").ok()
	r.contains("374", "381", "362")
	// A nonzero error counter is marked, so it can be found by eye in a
	// wide table.
	if !strings.Contains(r.Out, "*") {
		t.Errorf("expected nonzero error counters to be marked\n%s", r.Out)
	}
}

func TestCountersMissingDeviceIsReportedNotSkipped(t *testing.T) {
	// Only rxe_a exists: rxe_b's device was deleted, as `chaos
	// kill-device` would do. That is a fault, not an absence of data.
	vals := map[string]map[string]int64{"rxe_a": {"sent_pkts": 1}}

	r := newHarness(t).withEndpoints(2).withCounters(vals).run("counters").ok()
	r.contains("rdma-b", "device missing")
}

func TestCountersSingleEndpointFilter(t *testing.T) {
	r := newHarness(t).withEndpoints(2).withCounters(cleanCounters()).
		run("counters", "rdma-a").ok()
	r.contains("rdma-a")
	r.notContains("rdma-b")
}

func TestCountersAcceptsDeviceNameToo(t *testing.T) {
	// A user reading `rdma link show` output has the device name, not the
	// container name, in hand.
	r := newHarness(t).withEndpoints(2).withCounters(cleanCounters()).
		run("counters", "rxe_b").ok()
	r.contains("rdma-b")
	r.notContains("rdma-a\n")
}

func TestCountersUnknownEndpointIsUsageError(t *testing.T) {
	newHarness(t).withEndpoints(2).withCounters(cleanCounters()).
		run("counters", "rdma-zzz").usageErr().errContains("unknown endpoint")
}

func TestCountersDeltasNeedTwoSamples(t *testing.T) {
	// -no-wait is set by the harness, so the second sample is taken
	// immediately. Both samples read the same fixture, so every delta is
	// zero -- the point being that deltas are reported at all.
	r := newHarness(t).withEndpoints(2).withCounters(cleanCounters()).
		run("counters", "-deltas").ok()
	r.contains("deltas over")
}

func TestCountersJSONShape(t *testing.T) {
	r := newHarness(t).withEndpoints(2).asJSON().
		withCounters(cleanCounters()).run("counters").ok()
	v := r.json()

	if got := jsonField(t, v, "devices", "0", "endpoint"); got != "rdma-a" {
		t.Errorf("first device endpoint = %v, want rdma-a", got)
	}
	if got := jsonField(t, v, "devices", "0", "present"); got != true {
		t.Errorf("present = %v, want true", got)
	}
	if got := jsonField(t, v, "devices", "0", "counters", "sent_pkts"); got != float64(100000) {
		t.Errorf("sent_pkts = %v, want 100000", got)
	}
}

func TestCountersResetReportsAndDoesNotSample(t *testing.T) {
	r := newHarness(t).withEndpoints(2).withCounters(cleanCounters()).
		run("counters", "-reset").ok()
	r.contains("baseline reset")
	// Reset should not print a table.
	r.notContains("sent_pkts")
}

func TestCountersNoSysfsIsNotACrash(t *testing.T) {
	// No withCounters: SysfsRoot points nowhere, as on a machine with no
	// RDMA stack. Every device should read as missing, not panic.
	r := newHarness(t).withEndpoints(2).run("counters").ok()
	r.contains("device missing")
}

func TestCountersExplainDescribesEveryCounter(t *testing.T) {
	r := newHarness(t).run("counters", "-explain").ok()

	// The explanations are the reference documentation for reading a
	// counter table, so every served counter needs one.
	r.contains("retry_exceeded_err", "rcvd_seq_err", "sent_pkts", "ERROR?")

	// Error counters must be marked as such: "rcvd_rnr_err moved" means an
	// application flow-control problem, not a network one, and the
	// distinction only lands if the table says which are errors.
	if !strings.Contains(r.Out, "yes") || !strings.Contains(r.Out, "no") {
		t.Errorf("expected the error column to distinguish counters\n%s", r.Out)
	}
}

func TestCountersExplainNeedsNoLab(t *testing.T) {
	// Pure metadata: it must work with no sysfs and no kernel at all.
	h := newHarness(t)
	h.run("counters", "-explain").ok()
	if len(h.runner.calls) > 0 {
		t.Errorf("-explain should not run any commands, ran: %v", h.runner.calls)
	}
}

func TestCountersExplainJSON(t *testing.T) {
	r := newHarness(t).asJSON().run("counters", "-explain").ok()
	v := r.json()
	if got := jsonField(t, v, "0", "name"); got != "retry_exceeded_err" {
		t.Errorf("first counter = %v, want retry_exceeded_err (errors sort first)", got)
	}
}
