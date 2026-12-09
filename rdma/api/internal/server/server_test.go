package server

import (
	"bufio"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"testing"

	"github.com/jeremykast/rdma-lab/api/internal/lab"
	"github.com/jeremykast/rdma-lab/api/internal/testutil"
)

// Covers the original fabric/bench/incast/impair surface and the SSE
// framing. handlers_lab_test.go covers the counters/load/chaos/tune
// handlers; the fakeRunner, testServer, get and post helpers come from
// there.

// newServer is testServer's sibling for the cases that need the *Server
// itself rather than just its routes -- the single-run slot is on the
// struct, not reachable through the handler.
func newServer(t *testing.T, r lab.Runner) *Server {
	t.Helper()
	col := &lab.Collector{
		Runner: &testutil.Processes{Base: r},
		Cfg:    lab.DefaultConfig(),
		// Settling delays exist so a real perftest server can bind before
		// its client connects. Against a fake they are pure wall-clock.
		NoSettle: true,
	}
	return New(col, slog.New(slog.NewTextHandler(io.Discard, nil)))
}

// ── SSE framing ─────────────────────────────────────────────────────────────

// The event-stream framing is the contract with EventSource in the browser:
// "event: NAME\ndata: JSON\n\n". A wrong name or a missing blank line means
// the UI receives nothing at all, and both type-check cleanly on each side
// -- which is precisely the bug this file exists to catch.

type sseEvent struct {
	Name string
	Data string
}

func parseSSE(t *testing.T, body string) []sseEvent {
	t.Helper()
	var out []sseEvent
	var cur sseEvent
	sc := bufio.NewScanner(strings.NewReader(body))
	sc.Buffer(make([]byte, 0, 64*1024), 4*1024*1024)
	for sc.Scan() {
		line := sc.Text()
		switch {
		case strings.HasPrefix(line, "event: "):
			cur.Name = strings.TrimPrefix(line, "event: ")
		case strings.HasPrefix(line, "data: "):
			cur.Data = strings.TrimPrefix(line, "data: ")
		case line == "":
			if cur.Name != "" || cur.Data != "" {
				out = append(out, cur)
				cur = sseEvent{}
			}
		}
	}
	if cur.Name != "" || cur.Data != "" {
		out = append(out, cur)
	}
	return out
}

func eventNames(evs []sseEvent) []string {
	out := make([]string, len(evs))
	for i, e := range evs {
		out[i] = e.Name
	}
	return out
}

func findEvent(t *testing.T, evs []sseEvent, name string) sseEvent {
	t.Helper()
	for _, e := range evs {
		if e.Name == name {
			return e
		}
	}
	t.Fatalf("no %q event in the stream; got %v", name, eventNames(evs))
	return sseEvent{}
}

func decodeJSON(t *testing.T, b []byte) any {
	t.Helper()
	var v any
	if err := json.Unmarshal(b, &v); err != nil {
		t.Fatalf("not valid JSON: %v\n%s", err, b)
	}
	return v
}

// A real ib_send_bw summary: the one row of pure numbers.
const benchOut = ` #bytes     #iterations    BW peak[Gb/sec]    BW average[Gb/sec]   MsgRate[Mpps]
 65536      160000           3.62               3.58               0.006829
`

// benchRunner answers the client-side perftest exec with a real summary.
func benchRunner() fakeRunner {
	return fakeRunner{out: map[string][]byte{
		"docker exec rdma-b ib_send_bw -d rxe_b -x 1 -p 18515 --report_gbits 10.55.0.1": []byte(benchOut),
	}}
}

func TestBenchStreamsStartThenResult(t *testing.T) {
	s := newServer(t, benchRunner())
	rec := httptest.NewRecorder()
	s.Routes().ServeHTTP(rec, httptest.NewRequest(
		http.MethodPost, "/api/bench", strings.NewReader(`{"mode":"send"}`)))

	if rec.Code != http.StatusOK {
		t.Fatalf("status = %d, want 200\n%s", rec.Code, rec.Body)
	}
	if ct := rec.Header().Get("Content-Type"); ct != "text/event-stream" {
		t.Errorf("Content-Type = %q, want text/event-stream", ct)
	}
	// Without this a reverse proxy may buffer the whole response, and the
	// UI sees nothing until the run ends -- defeating the point.
	if rec.Header().Get("X-Accel-Buffering") != "no" {
		t.Errorf("X-Accel-Buffering not set; a proxy may buffer the stream")
	}

	evs := parseSSE(t, rec.Body.String())
	names := eventNames(evs)
	if len(names) < 2 || names[0] != "start" || names[len(names)-1] != "result" {
		t.Fatalf("event sequence = %v, want start ... result", names)
	}
}

func TestBenchResultEventCarriesParsedNumbers(t *testing.T) {
	s := newServer(t, benchRunner())
	rec := httptest.NewRecorder()
	s.Routes().ServeHTTP(rec, httptest.NewRequest(
		http.MethodPost, "/api/bench", strings.NewReader(`{"mode":"send"}`)))

	res := decodeJSON(t, []byte(findEvent(t, parseSSE(t, rec.Body.String()), "result").Data))
	m, ok := res.(map[string]any)
	if !ok {
		t.Fatalf("result payload is %T, want an object", res)
	}
	// The UI headlines the average, so it has to survive the round trip.
	if m["bwAvgGbps"] != 3.58 {
		t.Errorf("bwAvgGbps = %v, want 3.58", m["bwAvgGbps"])
	}
	if m["tool"] != "ib_send_bw" {
		t.Errorf("tool = %v, want ib_send_bw", m["tool"])
	}
}

func TestBenchRejectsMalformedBody(t *testing.T) {
	s := newServer(t, fakeRunner{})
	rec := httptest.NewRecorder()
	s.Routes().ServeHTTP(rec, httptest.NewRequest(
		http.MethodPost, "/api/bench", strings.NewReader(`{not json`)))

	if rec.Code != http.StatusBadRequest {
		t.Errorf("status = %d, want 400", rec.Code)
	}
}

func TestBenchUnknownModeStreamsAnErrorEvent(t *testing.T) {
	// The request is well-formed, so the failure arrives inside the
	// stream rather than as a status code: the client has already
	// committed to reading an event stream by then.
	s := newServer(t, fakeRunner{})
	rec := httptest.NewRecorder()
	s.Routes().ServeHTTP(rec, httptest.NewRequest(
		http.MethodPost, "/api/bench", strings.NewReader(`{"mode":"nonsense"}`)))

	ev := findEvent(t, parseSSE(t, rec.Body.String()), "error")
	if !strings.Contains(ev.Data, "nonsense") {
		t.Errorf("error event should name the bad mode: %s", ev.Data)
	}
}

// ── the single run slot ─────────────────────────────────────────────────────

// Only one benchmark may run at a time. Two concurrent perftest runs bind
// the same ports and silently report a fraction of the real throughput,
// which reads as a bad result rather than an error -- so the 409 matters.

func TestSecondBenchIsRejectedWhileOneRuns(t *testing.T) {
	s := newServer(t, fakeRunner{})

	if !s.acquire() {
		t.Fatal("first acquire should succeed")
	}
	defer s.release()

	rec := httptest.NewRecorder()
	s.Routes().ServeHTTP(rec, httptest.NewRequest(
		http.MethodPost, "/api/bench", strings.NewReader(`{"mode":"send"}`)))

	if rec.Code != http.StatusConflict {
		t.Errorf("status = %d, want 409 while a run is in flight", rec.Code)
	}
}

func TestTuneSharesTheRunSlotWithBench(t *testing.T) {
	// A sweep is a series of benchmarks, so it must contend for the same
	// slot: overlapping runs interfere with each other's numbers.
	s := newServer(t, fakeRunner{})
	if !s.acquire() {
		t.Fatal("first acquire should succeed")
	}
	defer s.release()

	rec := httptest.NewRecorder()
	s.Routes().ServeHTTP(rec, httptest.NewRequest(
		http.MethodPost, "/api/tune", strings.NewReader(`{"knob":"qp"}`)))

	if rec.Code != http.StatusConflict {
		t.Errorf("status = %d, want 409", rec.Code)
	}
}

func TestRunSlotIsReleasedAfterABench(t *testing.T) {
	// A slot that leaks would wedge the API until restart: every later run
	// would 409 forever.
	s := newServer(t, benchRunner())
	for i := 0; i < 2; i++ {
		rec := httptest.NewRecorder()
		s.Routes().ServeHTTP(rec, httptest.NewRequest(
			http.MethodPost, "/api/bench", strings.NewReader(`{"mode":"send"}`)))
		if rec.Code != http.StatusOK {
			t.Fatalf("run %d: status = %d, want 200 -- the slot leaked", i+1, rec.Code)
		}
	}
	if s.isRunning() {
		t.Error("run slot still held after the benchmarks finished")
	}
}

func TestConcurrentBenchesNeverOverlap(t *testing.T) {
	// The slot must admit exactly one run at a time. Counting winners is
	// not the way to check that: against a fake Runner a run finishes in
	// microseconds, so later goroutines legitimately find the slot free
	// again and several succeed in sequence. What must never happen is
	// two runs being inside the handler at once.
	s := newServer(t, benchRunner())

	var mu sync.Mutex
	inFlight, maxInFlight := 0, 0
	s.Col.Runner = countingRunner{
		inner: benchRunner(),
		enter: func() {
			mu.Lock()
			inFlight++
			if inFlight > maxInFlight {
				maxInFlight = inFlight
			}
			mu.Unlock()
		},
		leave: func() {
			mu.Lock()
			inFlight--
			mu.Unlock()
		},
	}

	const n = 8
	var wg sync.WaitGroup
	for range n {
		wg.Add(1)
		go func() {
			defer wg.Done()
			rec := httptest.NewRecorder()
			s.Routes().ServeHTTP(rec, httptest.NewRequest(
				http.MethodPost, "/api/bench", strings.NewReader(`{"mode":"send"}`)))
		}()
	}
	wg.Wait()

	if maxInFlight > 1 {
		t.Errorf("%d benchmarks ran concurrently; the slot must admit one at a time", maxInFlight)
	}
	if s.isRunning() {
		t.Error("run slot still held after every request finished")
	}
}

// countingRunner reports when a perftest command is in flight, so a test
// can observe overlap rather than infer it from status codes.
type countingRunner struct {
	inner        lab.Runner
	enter, leave func()
}

func (c countingRunner) Run(ctx context.Context, name string, args ...string) ([]byte, error) {
	// Only the client-side benchmark counts: the pkill cleanup calls run
	// outside the slot by design.
	isBench := false
	for _, a := range args {
		if strings.HasPrefix(a, "ib_") {
			isBench = true
		}
	}
	if !isBench {
		return c.inner.Run(ctx, name, args...)
	}
	c.enter()
	defer c.leave()
	return c.inner.Run(ctx, name, args...)
}

// ── incast ──────────────────────────────────────────────────────────────────

func TestIncastStreamsResultWithPerSenderBreakdown(t *testing.T) {
	// Every sender reports the same figure, so the split is even. The
	// per-sender breakdown is the interesting part of incast: the
	// aggregate alone hides the unfairness.
	out := map[string][]byte{}
	for _, s := range []string{"rdma-b", "rdma-c", "rdma-d"} {
		for p := 18515; p <= 18517; p++ {
			out["docker exec "+s+" ib_send_bw -d rxe_"+string(s[5])+
				" -x 1 -p "+itoa(int64(p))+" -D 10 --report_gbits 10.55.0.1"] = []byte(benchOut)
		}
	}
	s := newServer(t, fakeRunner{out: out})

	rec := httptest.NewRecorder()
	s.Routes().ServeHTTP(rec, httptest.NewRequest(
		http.MethodPost, "/api/incast", strings.NewReader(`{"receiver":"rdma-a","duration":10}`)))

	if rec.Code != http.StatusOK {
		t.Fatalf("status = %d, want 200", rec.Code)
	}
	res := decodeJSON(t, []byte(findEvent(t, parseSSE(t, rec.Body.String()), "result").Data))
	m := res.(map[string]any)

	if m["receiver"] != "rdma-a" {
		t.Errorf("receiver = %v, want rdma-a", m["receiver"])
	}
	senders, ok := m["senders"].([]any)
	if !ok || len(senders) != 3 {
		t.Fatalf("senders = %v, want 3 entries", m["senders"])
	}
}

func TestIncastRejectsMalformedBody(t *testing.T) {
	s := newServer(t, fakeRunner{})
	rec := httptest.NewRecorder()
	s.Routes().ServeHTTP(rec, httptest.NewRequest(
		http.MethodPost, "/api/incast", strings.NewReader(`{`)))

	if rec.Code != http.StatusBadRequest {
		t.Errorf("status = %d, want 400", rec.Code)
	}
}

// ── impair ──────────────────────────────────────────────────────────────────

func TestImpairAppliesToEveryEndpointByDefault(t *testing.T) {
	h := testServer(t, fakeRunner{}, "")
	rec := post(t, h, "/api/impair", `{"kind":"loss","lossPct":1}`)

	if rec.Code != http.StatusOK {
		t.Fatalf("status = %d, want 200\n%s", rec.Code, rec.Body)
	}
	v := decodeJSON(t, rec.Body.Bytes()).(map[string]any)
	applied, ok := v["applied"].([]any)
	if !ok || len(applied) != 4 {
		t.Errorf("applied = %v, want all four endpoints", v["applied"])
	}
}

func TestImpairRejectsMissingValue(t *testing.T) {
	// loss with no percentage is a request that cannot be carried out, and
	// silently applying nothing would look like success.
	h := testServer(t, fakeRunner{}, "")
	rec := post(t, h, "/api/impair", `{"kind":"loss"}`)

	if rec.Code != http.StatusBadRequest {
		t.Errorf("status = %d, want 400", rec.Code)
	}
}

func TestImpairRejectsUnknownKind(t *testing.T) {
	h := testServer(t, fakeRunner{}, "")
	if rec := post(t, h, "/api/impair", `{"kind":"nonsense"}`); rec.Code != http.StatusBadRequest {
		t.Errorf("status = %d, want 400", rec.Code)
	}
}

func TestImpairClearNeedsNoValue(t *testing.T) {
	h := testServer(t, fakeRunner{}, "")
	if rec := post(t, h, "/api/impair", `{"kind":"clear"}`); rec.Code != http.StatusOK {
		t.Errorf("status = %d, want 200\n%s", rec.Code, rec.Body)
	}
}

// ── fabric, health, config ──────────────────────────────────────────────────

func TestHealthReportsBenchState(t *testing.T) {
	s := newServer(t, fakeRunner{})

	rec := httptest.NewRecorder()
	s.Routes().ServeHTTP(rec, httptest.NewRequest(http.MethodGet, "/api/health", nil))
	v := decodeJSON(t, rec.Body.Bytes()).(map[string]any)
	if v["ok"] != true {
		t.Errorf("ok = %v, want true", v["ok"])
	}
	if v["benchRunning"] != false {
		t.Errorf("benchRunning = %v, want false when idle", v["benchRunning"])
	}

	// And it must reflect a run in flight, since the UI uses it to decide
	// whether to offer the button.
	s.acquire()
	defer s.release()
	rec = httptest.NewRecorder()
	s.Routes().ServeHTTP(rec, httptest.NewRequest(http.MethodGet, "/api/health", nil))
	v = decodeJSON(t, rec.Body.Bytes()).(map[string]any)
	if v["benchRunning"] != true {
		t.Errorf("benchRunning = %v, want true while a run holds the slot", v["benchRunning"])
	}
}

func TestConfigMirrorsTheCollector(t *testing.T) {
	h := testServer(t, fakeRunner{}, "")
	rec := get(t, h, "/api/config")

	v := decodeJSON(t, rec.Body.Bytes()).(map[string]any)
	if v["endpointCount"] != float64(4) {
		t.Errorf("endpointCount = %v, want 4", v["endpointCount"])
	}
	if v["bridge"] != "rdma-br0" {
		t.Errorf("bridge = %v, want rdma-br0", v["bridge"])
	}
}

func TestFabricReturnsEveryEndpointEvenWithNothingRunning(t *testing.T) {
	// The endpoint list is generated from config rather than discovered,
	// so a completely dead lab still reports four endpoints -- all down.
	// Returning fewer would hide the fault instead of showing it.
	h := testServer(t, fakeRunner{}, "")
	rec := get(t, h, "/api/fabric")

	if rec.Code != http.StatusOK {
		t.Fatalf("status = %d, want 200", rec.Code)
	}
	v := decodeJSON(t, rec.Body.Bytes()).(map[string]any)
	eps, ok := v["endpoints"].([]any)
	if !ok || len(eps) != 4 {
		t.Fatalf("endpoints = %v, want 4", v["endpoints"])
	}
	if v["health"] != "down" {
		t.Errorf("health = %v, want down for a lab with nothing running", v["health"])
	}
	// And it must say why, rather than just colouring things red.
	if warns, _ := v["warnings"].([]any); len(warns) == 0 {
		t.Error("expected warnings explaining what is wrong")
	}
}

// ── CORS ────────────────────────────────────────────────────────────────────

// The Vite dev server calls the API from a different origin, so a missing
// header breaks development with a browser-console error and no server-side
// symptom at all.

func TestOriginsRejectBeforeMutation(t *testing.T) {
	for _, origin := range []string{"https://evil.example", "null", "http://localhost:3000.evil.example"} {
		for _, method := range []string{"OPTIONS", "POST"} {
			srv := newServer(t, fakeRunner{})
			srv.TrustedOrigins = map[string]bool{"http://localhost:3000": true}
			called := false
			srv.CheckMutation = func(context.Context) error { called = true; return nil }
			req := httptest.NewRequest(method, "/api/chaos", strings.NewReader(`{"action":"kill-container","endpoint":"rdma-a"}`))
			req.Header.Set("Origin", origin)
			rec := httptest.NewRecorder()
			srv.Routes().ServeHTTP(rec, req)
			if rec.Code != 403 || called || rec.Header().Get("Access-Control-Allow-Origin") != "" {
				t.Fatalf("accepted %s %s: %d", method, origin, rec.Code)
			}
		}
	}
}
func TestTrustedOriginAndNativeRequests(t *testing.T) {
	srv := newServer(t, fakeRunner{})
	srv.TrustedOrigins = map[string]bool{"http://localhost:3000": true}
	for _, origin := range []string{"http://localhost:3000", ""} {
		req := httptest.NewRequest("POST", "/api/counters/reset", nil)
		req.Header.Set("Origin", origin)
		rec := httptest.NewRecorder()
		srv.Routes().ServeHTTP(rec, req)
		if rec.Code != 200 || rec.Header().Get("Access-Control-Allow-Origin") != origin {
			t.Fatalf("trusted request rejected: %d", rec.Code)
		}
	}
	req := httptest.NewRequest("OPTIONS", "/api/chaos", nil)
	req.Header.Set("Origin", "http://localhost:3000")
	rec := httptest.NewRecorder()
	srv.Routes().ServeHTTP(rec, req)
	if rec.Code != 204 || !strings.Contains(rec.Header().Get("Access-Control-Allow-Methods"), "POST") {
		t.Fatal("trusted preflight failed")
	}
}

func TestGETOnAPostRouteIsRejected(t *testing.T) {
	// Go's ServeMux matches on method, so a GET to a POST-only route must
	// not fall through to something else.
	h := testServer(t, fakeRunner{}, "")
	if rec := get(t, h, "/api/bench"); rec.Code == http.StatusOK {
		t.Errorf("GET /api/bench returned 200; want a method rejection")
	}
}

// ── counters stream, reset, and load ────────────────────────────────────────

// streamRecorder is an http.ResponseWriter that supports Flush and cancels
// the request context once it has seen enough events. The counters stream
// runs until the client disconnects, so a test has to be the one to hang up.
type streamRecorder struct {
	mu     sync.Mutex
	buf    strings.Builder
	header http.Header
	code   int

	stopAfter int
	flushes   int
	cancel    context.CancelFunc
}

func newStreamRecorder(stopAfter int) *streamRecorder {
	return &streamRecorder{header: http.Header{}, stopAfter: stopAfter}
}

func (s *streamRecorder) Header() http.Header { return s.header }

func (s *streamRecorder) Write(b []byte) (int, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.buf.Write(b)
}

func (s *streamRecorder) WriteHeader(code int) { s.code = code }

func (s *streamRecorder) Flush() {
	s.mu.Lock()
	s.flushes++
	done := s.flushes >= s.stopAfter
	s.mu.Unlock()
	// Disconnect once the expected events have arrived, the way a browser
	// closing the EventSource would.
	if done && s.cancel != nil {
		s.cancel()
	}
}

func (s *streamRecorder) body() string {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.buf.String()
}

func TestCountersStreamPushesSamplesUntilTheClientLeaves(t *testing.T) {
	root := fakeSysfs(t, map[string]map[string]int64{
		"rxe_a": {"sent_pkts": 1000, "rcvd_seq_err": 0},
		"rxe_b": {"sent_pkts": 2000, "rcvd_seq_err": 4},
	})
	col := &lab.Collector{Runner: fakeRunner{}, Cfg: lab.DefaultConfig(), SysfsRoot: root}
	s := New(col, slog.New(slog.NewTextHandler(io.Discard, nil)))

	// newStream flushes its header, then each event flushes again. Stop on
	// the second flush: header plus the immediate first sample.
	rec := newStreamRecorder(2)
	ctx, cancel := context.WithCancel(context.Background())
	rec.cancel = cancel
	defer cancel()

	req := httptest.NewRequest(http.MethodGet, "/api/counters/stream", nil).WithContext(ctx)
	s.Routes().ServeHTTP(rec, req)

	if ct := rec.Header().Get("Content-Type"); ct != "text/event-stream" {
		t.Errorf("Content-Type = %q, want text/event-stream", ct)
	}

	evs := parseSSE(t, rec.body())
	if len(evs) == 0 {
		t.Fatalf("no events; the first sample should arrive immediately so the "+
			"chart is not blank for a second\n%s", rec.body())
	}
	// The event NAME is the contract with EventSource.addEventListener.
	if evs[0].Name != "counters" {
		t.Errorf("first event = %q, want %q", evs[0].Name, "counters")
	}

	v := decodeJSON(t, []byte(evs[0].Data)).(map[string]any)
	devs, ok := v["devices"].([]any)
	if !ok || len(devs) == 0 {
		t.Fatalf("stream payload carried no devices: %s", evs[0].Data)
	}
}

func TestCountersResetSucceeds(t *testing.T) {
	root := fakeSysfs(t, map[string]map[string]int64{"rxe_a": {"sent_pkts": 1}})
	h := testServer(t, fakeRunner{}, root)

	if rec := post(t, h, "/api/counters/reset", ""); rec.Code != http.StatusOK {
		t.Errorf("status = %d, want 200", rec.Code)
	}
}

func TestCountersResetClearsTheDeltaBaseline(t *testing.T) {
	root := fakeSysfs(t, map[string]map[string]int64{"rxe_a": {"sent_pkts": 100}})
	h := testServer(t, fakeRunner{}, root)

	// Two samples establish a baseline, so the second carries deltas.
	get(t, h, "/api/counters")
	second := decodeJSON(t, get(t, h, "/api/counters").Body.Bytes()).(map[string]any)
	if devs := second["devices"].([]any); len(devs) > 0 {
		if _, hasDeltas := devs[0].(map[string]any)["deltas"]; !hasDeltas {
			t.Fatal("second sample should carry deltas")
		}
	}

	// After a reset the next sample has nothing to compare against again.
	post(t, h, "/api/counters/reset", "")
	third := decodeJSON(t, get(t, h, "/api/counters").Body.Bytes()).(map[string]any)
	if devs := third["devices"].([]any); len(devs) > 0 {
		if _, hasDeltas := devs[0].(map[string]any)["deltas"]; hasDeltas {
			t.Error("sample after a reset should carry no deltas")
		}
	}
}

func TestLoadStartAndStop(t *testing.T) {
	s := newServer(t, fakeRunner{})

	rec := httptest.NewRecorder()
	s.Routes().ServeHTTP(rec, httptest.NewRequest(
		http.MethodPost, "/api/load/start", strings.NewReader(`{"topology":"pairwise","mode":"send"}`)))
	if rec.Code != http.StatusOK {
		t.Fatalf("start status = %d, want 200\n%s", rec.Code, rec.Body)
	}
	v := decodeJSON(t, rec.Body.Bytes()).(map[string]any)
	if v["running"] != true {
		t.Errorf("running = %v, want true after start", v["running"])
	}
	// Four endpoints pair off into two flows.
	if flows, _ := v["flows"].([]any); len(flows) != 2 {
		t.Errorf("flows = %v, want 2 for pairwise across four endpoints", v["flows"])
	}

	rec = httptest.NewRecorder()
	s.Routes().ServeHTTP(rec, httptest.NewRequest(http.MethodPost, "/api/load/stop", nil))
	if rec.Code != http.StatusOK {
		t.Fatalf("stop status = %d, want 200", rec.Code)
	}
	if decodeJSON(t, rec.Body.Bytes()).(map[string]any)["running"] != false {
		t.Error("running should be false after stop")
	}
}

func TestLoadStartRejectsLatencyMode(t *testing.T) {
	// Latency tools report no bandwidth, so holding traffic open with one
	// measures nothing.
	s := newServer(t, fakeRunner{})
	rec := httptest.NewRecorder()
	s.Routes().ServeHTTP(rec, httptest.NewRequest(
		http.MethodPost, "/api/load/start", strings.NewReader(`{"mode":"send-lat"}`)))

	if rec.Code != http.StatusBadRequest {
		t.Errorf("status = %d, want 400", rec.Code)
	}
}

func TestLoadStartRejectsMalformedBody(t *testing.T) {
	s := newServer(t, fakeRunner{})
	rec := httptest.NewRecorder()
	s.Routes().ServeHTTP(rec, httptest.NewRequest(
		http.MethodPost, "/api/load/start", strings.NewReader(`{oops`)))

	if rec.Code != http.StatusBadRequest {
		t.Errorf("status = %d, want 400", rec.Code)
	}
}

// Load deliberately does NOT take the single run slot: the whole point is
// to leave traffic running while benchmarks and impairment happen.
func TestLoadDoesNotTakeTheBenchSlot(t *testing.T) {
	s := newServer(t, fakeRunner{})

	rec := httptest.NewRecorder()
	s.Routes().ServeHTTP(rec, httptest.NewRequest(
		http.MethodPost, "/api/load/start", strings.NewReader(`{"topology":"pairwise"}`)))
	if rec.Code != http.StatusOK {
		t.Fatalf("load start = %d, want 200", rec.Code)
	}

	if s.isRunning() {
		t.Error("load took the bench slot; impairment and benchmarks could not run alongside it")
	}
}

func TestMutationPreflightProtectsExistingLab(t *testing.T) {
	s := newServer(t, &fakeRunner{})
	s.CheckMutation = func(context.Context) error { return fmt.Errorf("foreign RDMA container") }
	rec := httptest.NewRecorder()
	s.Routes().ServeHTTP(rec, httptest.NewRequest(http.MethodPost, "/api/chaos", strings.NewReader(`{"action":"restore"}`)))
	if rec.Code != http.StatusConflict || !strings.Contains(rec.Body.String(), "foreign RDMA container") {
		t.Fatalf("got %d %s", rec.Code, rec.Body.String())
	}
	// Read-only health remains usable when mutation is blocked.
	rec = httptest.NewRecorder()
	s.Routes().ServeHTTP(rec, httptest.NewRequest(http.MethodGet, "/api/health", nil))
	if rec.Code != http.StatusOK {
		t.Fatalf("health: %d", rec.Code)
	}
}
