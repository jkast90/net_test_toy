package server

import (
	"context"
	"encoding/json"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/jeremykast/rdma-lab/api/internal/lab"
)

// The HTTP layer is where a regression breaks the UI silently: a renamed
// field or a route that starts 404ing looks like a front-end bug. These
// tests pin the contract without needing a VM — the collector reaches the
// outside world only through a Runner and a sysfs root, and both are
// substituted here.

// fakeRunner replays canned command output.
type fakeRunner struct {
	out map[string][]byte
	err map[string]error
}

func (f fakeRunner) Run(_ context.Context, name string, args ...string) ([]byte, error) {
	key := strings.Join(append([]string{name}, args...), " ")
	if e, ok := f.err[key]; ok {
		return nil, e
	}
	return f.out[key], nil
}

// fakeSysfs writes a counter tree for the given devices, so the counters
// handler has something to read.
func fakeSysfs(t *testing.T, devs map[string]map[string]int64) string {
	t.Helper()
	root := t.TempDir()
	for dev, counters := range devs {
		dir := filepath.Join(root, "class", "infiniband", dev, "ports", "1", "hw_counters")
		if err := os.MkdirAll(dir, 0o755); err != nil {
			t.Fatalf("mkdir %s: %v", dir, err)
		}
		for name, v := range counters {
			p := filepath.Join(dir, name)
			if err := os.WriteFile(p, []byte(strings.TrimSpace(itoa(v))+"\n"), 0o644); err != nil {
				t.Fatalf("write %s: %v", p, err)
			}
		}
	}
	return root
}

func itoa(v int64) string {
	b, _ := json.Marshal(v)
	return string(b)
}

func testServer(t *testing.T, r lab.Runner, sysfsRoot string) http.Handler {
	t.Helper()
	col := &lab.Collector{
		Runner:    r,
		Cfg:       lab.DefaultConfig(),
		SysfsRoot: sysfsRoot,
	}
	return New(col, slog.New(slog.NewTextHandler(io.Discard, nil))).Routes()
}

func get(t *testing.T, h http.Handler, path string) *httptest.ResponseRecorder {
	t.Helper()
	rec := httptest.NewRecorder()
	h.ServeHTTP(rec, httptest.NewRequest(http.MethodGet, path, nil))
	return rec
}

func post(t *testing.T, h http.Handler, path, body string) *httptest.ResponseRecorder {
	t.Helper()
	rec := httptest.NewRecorder()
	h.ServeHTTP(rec, httptest.NewRequest(http.MethodPost, path, strings.NewReader(body)))
	return rec
}

func TestCountersReportsDevicesFromSysfs(t *testing.T) {
	root := fakeSysfs(t, map[string]map[string]int64{
		"rxe_a": {"retry_exceeded_err": 0, "rcvd_seq_err": 7, "sent_pkts": 1000},
		"rxe_b": {"retry_exceeded_err": 3, "rcvd_seq_err": 0, "sent_pkts": 2000},
	})
	h := testServer(t, fakeRunner{}, root)

	rec := get(t, h, "/api/counters")
	if rec.Code != http.StatusOK {
		t.Fatalf("status = %d, want 200", rec.Code)
	}
	var snap lab.CountersSnapshot
	if err := json.Unmarshal(rec.Body.Bytes(), &snap); err != nil {
		t.Fatalf("decode: %v", err)
	}

	// DefaultConfig has four endpoints; only two have a counter tree, and
	// the others must still appear so the UI can show them as missing
	// rather than silently omitting a broken device.
	if len(snap.Devices) != 4 {
		t.Fatalf("got %d devices, want 4", len(snap.Devices))
	}
	byDev := map[string]lab.CounterSet{}
	for _, d := range snap.Devices {
		byDev[d.Device] = d
	}
	if got := byDev["rxe_a"]; !got.Present || got.Counters["rcvd_seq_err"] != 7 {
		t.Errorf("rxe_a = %+v, want present with rcvd_seq_err 7", got)
	}
	if got := byDev["rxe_c"]; got.Present {
		t.Errorf("rxe_c has no sysfs tree, want Present=false, got %+v", got)
	}
}

func TestCountersDeltasAppearOnSecondCall(t *testing.T) {
	// The first sample has no baseline to compare against, so it carries no
	// deltas. The UI relies on that to avoid drawing a huge fake spike from
	// counters that are cumulative over the device's lifetime.
	root := fakeSysfs(t, map[string]map[string]int64{
		"rxe_a": {"rcvd_seq_err": 5},
	})
	h := testServer(t, fakeRunner{}, root)

	var first lab.CountersSnapshot
	if err := json.Unmarshal(get(t, h, "/api/counters").Body.Bytes(), &first); err != nil {
		t.Fatalf("decode: %v", err)
	}
	for _, d := range first.Devices {
		if d.Deltas != nil {
			t.Errorf("%s: first sample must carry no deltas, got %v", d.Device, d.Deltas)
		}
	}

	var second lab.CountersSnapshot
	if err := json.Unmarshal(get(t, h, "/api/counters").Body.Bytes(), &second); err != nil {
		t.Fatalf("decode: %v", err)
	}
	for _, d := range second.Devices {
		if !d.Present {
			continue
		}
		if d.Deltas == nil {
			t.Errorf("%s: second sample should carry deltas", d.Device)
		}
	}
}

func TestCountersMetaDescribesEveryCounter(t *testing.T) {
	// The UI renders these descriptions rather than hardcoding them, so an
	// entry without help text would surface as a blank tooltip.
	h := testServer(t, fakeRunner{}, t.TempDir())
	rec := get(t, h, "/api/counters/meta")
	if rec.Code != http.StatusOK {
		t.Fatalf("status = %d, want 200", rec.Code)
	}
	var meta []lab.CounterMeta
	if err := json.Unmarshal(rec.Body.Bytes(), &meta); err != nil {
		t.Fatalf("decode: %v", err)
	}
	if len(meta) == 0 {
		t.Fatal("no counter metadata returned")
	}
	for _, m := range meta {
		if m.Name == "" || m.Help == "" {
			t.Errorf("incomplete metadata entry: %+v", m)
		}
	}
	// retry_exceeded_err is the one that marks a dead queue pair; if it
	// ever stops being flagged as an error the UI stops highlighting it.
	var found bool
	for _, m := range meta {
		if m.Name == "retry_exceeded_err" {
			found = true
			if !m.IsError {
				t.Error("retry_exceeded_err must be flagged as an error counter")
			}
		}
	}
	if !found {
		t.Error("retry_exceeded_err missing from metadata")
	}
}

func TestQueuePairsEndpointReturnsArrayWhenIdle(t *testing.T) {
	// An idle lab has no queue pairs. The handler must still return [] and
	// not null, or the UI has to nil-check before mapping.
	r := fakeRunner{out: map[string][]byte{
		"rdma -j resource show qp": []byte(`[]`),
	}}
	rec := get(t, testServer(t, r, t.TempDir()), "/api/qp")
	if rec.Code != http.StatusOK {
		t.Fatalf("status = %d, want 200", rec.Code)
	}
	if body := strings.TrimSpace(rec.Body.String()); body != "[]" {
		t.Errorf("body = %q, want []", body)
	}
}

func TestChaosActionsAreDescribed(t *testing.T) {
	h := testServer(t, fakeRunner{}, t.TempDir())
	rec := get(t, h, "/api/chaos/actions")
	if rec.Code != http.StatusOK {
		t.Fatalf("status = %d, want 200", rec.Code)
	}
	var actions map[string]string
	if err := json.Unmarshal(rec.Body.Bytes(), &actions); err != nil {
		t.Fatalf("decode: %v", err)
	}
	for _, want := range []string{"kill-device", "kill-container", "link-down", "link-up", "restore"} {
		if actions[want] == "" {
			t.Errorf("action %q missing or undescribed", want)
		}
	}
}

func TestChaosRejectsUnknownAction(t *testing.T) {
	// Guards the command line: the action name selects a fixed command, and
	// an unrecognised one must be refused rather than passed through.
	h := testServer(t, fakeRunner{}, t.TempDir())
	rec := post(t, h, "/api/chaos", `{"action":"rm -rf /","endpoint":"rdma-a"}`)
	if rec.Code != http.StatusBadRequest {
		t.Fatalf("status = %d, want 400", rec.Code)
	}
}

func TestChaosRejectsMalformedBody(t *testing.T) {
	h := testServer(t, fakeRunner{}, t.TempDir())
	if rec := post(t, h, "/api/chaos", `{`); rec.Code != http.StatusBadRequest {
		t.Fatalf("status = %d, want 400", rec.Code)
	}
}

func TestChaosLinkDownReportsRecoverable(t *testing.T) {
	h := testServer(t, fakeRunner{}, t.TempDir())
	rec := post(t, h, "/api/chaos", `{"action":"link-down","endpoint":"rdma-b"}`)
	if rec.Code != http.StatusOK {
		t.Fatalf("status = %d, want 200: %s", rec.Code, rec.Body)
	}
	var res lab.ChaosResult
	if err := json.Unmarshal(rec.Body.Bytes(), &res); err != nil {
		t.Fatalf("decode: %v", err)
	}
	// The UI warns before firing anything not recoverable, so this flag
	// carrying the wrong value is a real user-facing bug.
	if !res.Applied || !res.Recoverable {
		t.Errorf("link-down = %+v, want applied and recoverable", res)
	}
}

func TestTuneKnobsAreDescribed(t *testing.T) {
	h := testServer(t, fakeRunner{}, t.TempDir())
	rec := get(t, h, "/api/tune/knobs")
	if rec.Code != http.StatusOK {
		t.Fatalf("status = %d, want 200", rec.Code)
	}
	var knobs map[string]string
	if err := json.Unmarshal(rec.Body.Bytes(), &knobs); err != nil {
		t.Fatalf("decode: %v", err)
	}
	for _, want := range []string{"qp", "size", "depth", "inline"} {
		if knobs[want] == "" {
			t.Errorf("knob %q missing or undescribed", want)
		}
	}
}

func TestTuneRejectsLatencyMode(t *testing.T) {
	// A latency tool prints no bandwidth column, so the sweep would be a
	// list of zeros. Better to refuse than to render a flat line.
	h := testServer(t, fakeRunner{}, t.TempDir())
	rec := post(t, h, "/api/tune", `{"knob":"qp","mode":"send-lat"}`)
	// The sweep streams, so the rejection arrives as an SSE error event
	// rather than a status code.
	if rec.Code == http.StatusOK && !strings.Contains(rec.Body.String(), "error") {
		t.Errorf("expected a rejection for a latency mode, got: %s", rec.Body)
	}
}

// Load start/stop, the counter stream and the reset endpoint are covered in
// server_test.go; this file deliberately does not repeat them.

func TestUnknownRouteIs404(t *testing.T) {
	h := testServer(t, fakeRunner{}, t.TempDir())
	if rec := get(t, h, "/api/nope"); rec.Code != http.StatusNotFound {
		t.Errorf("status = %d, want 404", rec.Code)
	}
}
