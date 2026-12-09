package cli

import (
	"bytes"
	"context"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"

	"github.com/jeremykast/rdma-lab/api/internal/lab"
	"github.com/jeremykast/rdma-lab/api/internal/testutil"
)

// These tests drive whole commands end to end. Nothing here touches a real
// kernel, a container, or the network: commands reach the outside world only
// through lab.Runner and (for counters) the sysfs root, and both are
// substituted below. That is what makes the CLI coverable on a Mac with no
// RDMA stack at all.

// fakeRunner answers commands from a table of canned output, and records
// every call so a test can assert on what the CLI actually tried to run.
type fakeRunner struct {
	mu sync.Mutex

	// responses maps a matcher to its output. The first matcher whose
	// substrings all appear in the command line wins, so a test can pin
	// "docker exec rdma-b ib_send_bw" without writing the whole argv.
	responses []fakeResponse

	// calls records every command, joined with spaces.
	calls []string
}

type fakeResponse struct {
	match []string
	out   string
	err   error
}

// respond registers output for commands containing all of match.
func (f *fakeRunner) respond(out string, match ...string) *fakeRunner {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.responses = append(f.responses, fakeResponse{match: match, out: out})
	return f
}

// prepend registers output that takes precedence over anything already
// registered, for overriding one source of an otherwise-healthy lab.
func (f *fakeRunner) prepend(out string, match ...string) *fakeRunner {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.responses = append([]fakeResponse{{match: match, out: out}}, f.responses...)
	return f
}

// fail registers an error for commands containing all of match.
func (f *fakeRunner) fail(err error, match ...string) *fakeRunner {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.responses = append(f.responses, fakeResponse{match: match, err: err})
	return f
}

func (f *fakeRunner) Run(ctx context.Context, name string, args ...string) ([]byte, error) {
	line := name + " " + strings.Join(args, " ")
	tokens := append([]string{name}, args...)

	f.mu.Lock()
	f.calls = append(f.calls, line)
	responses := make([]fakeResponse, len(f.responses))
	copy(responses, f.responses)
	f.mu.Unlock()

	for _, r := range responses {
		if matchesTokens(tokens, r.match) {
			if r.err != nil {
				return nil, r.err
			}
			return []byte(r.out), nil
		}
	}
	// An unmatched command returns empty rather than failing: most of what
	// the collector runs is best-effort, and a test should only have to
	// stub the parts it cares about.
	return nil, nil
}

// matchesTokens reports whether every matcher appears as a WHOLE argument.
//
// Whole-token matching rather than substring: `ip -j link show rdma-br0`
// would otherwise be matched by a matcher for `rdma`, because the bridge
// name contains it. That silently returned `rdma link show` output for the
// bridge query and made a healthy bridge read as down.
func matchesTokens(tokens, match []string) bool {
	for _, m := range match {
		found := false
		for _, tok := range tokens {
			if tok == m {
				found = true
				break
			}
		}
		if !found {
			return false
		}
	}
	return true
}

// matchesAll is the same test against a recorded command line, for the
// assertion helpers, which only have the joined string.
func matchesAll(line string, match []string) bool {
	return matchesTokens(strings.Fields(line), match)
}

// ran reports whether any recorded call contains all of match.
func (f *fakeRunner) ran(match ...string) bool {
	f.mu.Lock()
	defer f.mu.Unlock()
	for _, c := range f.calls {
		if matchesAll(c, match) {
			return true
		}
	}
	return false
}

// countRan returns how many recorded calls contain all of match.
func (f *fakeRunner) countRan(match ...string) int {
	f.mu.Lock()
	defer f.mu.Unlock()
	n := 0
	for _, c := range f.calls {
		if matchesAll(c, match) {
			n++
		}
	}
	return n
}

// result is what a driven command produced.
type result struct {
	t      *testing.T
	Out    string
	Errout string
	Err    error
	Runner *fakeRunner
}

// harness builds an Env wired to a fake runner and buffers.
type harness struct {
	t      *testing.T
	runner *fakeRunner
	cfg    lab.Config
	sysfs  string
	json   bool
}

func newHarness(t *testing.T) *harness {
	t.Helper()
	return &harness{
		t:      t,
		runner: &fakeRunner{},
		cfg:    lab.Config{EndpointCount: 4, Subnet: "10.55.0", SubnetCIDR: 24, Bridge: "rdma-br0"},
	}
}

func (h *harness) withEndpoints(n int) *harness { h.cfg.EndpointCount = n; return h }
func (h *harness) asJSON() *harness             { h.json = true; return h }

// withCounters writes a fake sysfs tree, so the counters command can be
// tested without a kernel. values maps device -> counter -> value.
func (h *harness) withCounters(values map[string]map[string]int64) *harness {
	h.t.Helper()
	root := h.t.TempDir()
	for dev, counters := range values {
		dir := filepath.Join(root, "class/infiniband", dev, "ports", "1", "hw_counters")
		if err := os.MkdirAll(dir, 0o755); err != nil {
			h.t.Fatalf("creating fake sysfs: %v", err)
		}
		for name, v := range counters {
			f := filepath.Join(dir, name)
			if err := os.WriteFile(f, []byte(fmt.Sprintln(v)), 0o644); err != nil {
				h.t.Fatalf("writing %s: %v", f, err)
			}
		}
	}
	h.sysfs = root
	return h
}

// run drives one command line and captures everything it produced.
func (h *harness) run(args ...string) *result {
	h.t.Helper()
	var out, errout bytes.Buffer
	env := &Env{
		Col: &lab.Collector{
			Runner:    &testutil.Processes{Base: h.runner},
			Cfg:       h.cfg,
			SysfsRoot: h.sysfs,
			// Settling delays exist so a real perftest server can bind
			// before its client connects. Against a fake Runner they are
			// pure wall-clock: a tuning sweep would sleep for a minute.
			NoSettle: true,
		},
		Out:  &out,
		Err:  &errout,
		JSON: h.json,
		// Settling delays exist for real hardware; waiting for them would
		// add seconds per test for no signal.
		NoWait: true,
	}
	err := Run(context.Background(), env, args)
	return &result{t: h.t, Out: out.String(), Errout: errout.String(), Err: err, Runner: h.runner}
}

// ── assertions ──────────────────────────────────────────────────────────────

func (r *result) ok() *result {
	r.t.Helper()
	if r.Err != nil {
		r.t.Fatalf("expected success, got error: %v\nstdout:\n%s", r.Err, r.Out)
	}
	return r
}

func (r *result) failed() *result {
	r.t.Helper()
	if r.Err == nil {
		r.t.Fatalf("expected an error, got success\nstdout:\n%s", r.Out)
	}
	return r
}

// usageErr asserts the command failed the way a typo should: with ErrUsage,
// which main turns into exit 2 rather than exit 1.
func (r *result) usageErr() *result {
	r.t.Helper()
	r.failed()
	if !strings.Contains(r.Err.Error(), "usage") {
		r.t.Fatalf("expected a usage error, got: %v", r.Err)
	}
	return r
}

func (r *result) contains(want ...string) *result {
	r.t.Helper()
	for _, w := range want {
		if !strings.Contains(r.Out, w) {
			r.t.Errorf("stdout missing %q\n--- stdout ---\n%s", w, r.Out)
		}
	}
	return r
}

func (r *result) notContains(unwanted ...string) *result {
	r.t.Helper()
	for _, u := range unwanted {
		if strings.Contains(r.Out, u) {
			r.t.Errorf("stdout unexpectedly contains %q\n--- stdout ---\n%s", u, r.Out)
		}
	}
	return r
}

func (r *result) errContains(want string) *result {
	r.t.Helper()
	if r.Err == nil {
		r.t.Fatalf("expected error containing %q, got success", want)
	}
	if !strings.Contains(r.Err.Error(), want) {
		r.t.Errorf("error %q does not contain %q", r.Err, want)
	}
	return r
}

// json decodes stdout, failing the test if it is not valid JSON. This is
// the assertion that -json output is actually machine-readable.
func (r *result) json() any {
	r.t.Helper()
	return decodeJSON(r.t, r.Out)
}

func (r *result) ranCommand(match ...string) *result {
	r.t.Helper()
	if !r.Runner.ran(match...) {
		r.t.Errorf("expected a command matching %v\n--- commands run ---\n%s",
			match, strings.Join(r.Runner.calls, "\n"))
	}
	return r
}

func (r *result) didNotRun(match ...string) *result {
	r.t.Helper()
	if r.Runner.ran(match...) {
		r.t.Errorf("expected NO command matching %v, but one ran\n--- commands run ---\n%s",
			match, strings.Join(r.Runner.calls, "\n"))
	}
	return r
}
