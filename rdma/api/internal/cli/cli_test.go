package cli

import (
	"bytes"
	"strings"
	"testing"
)

func TestNoArgsPrintsUsage(t *testing.T) {
	r := newHarness(t).run().ok()
	r.contains("Usage:", "fabric", "bench", "chaos")
}

func TestHelpListsEveryCommand(t *testing.T) {
	r := newHarness(t).run("help").ok()
	for _, c := range Commands() {
		r.contains(c.Name)
	}
}

func TestHelpForOneCommand(t *testing.T) {
	r := newHarness(t).run("help", "counters").ok()
	// The long help is where the counters are actually explained.
	r.contains("counters", "retry_exceeded_err", "loss cliff")
}

func TestHelpForUnknownCommandIsUsageError(t *testing.T) {
	newHarness(t).run("help", "nonsense").usageErr()
}

func TestUnknownCommandIsUsageError(t *testing.T) {
	newHarness(t).run("nonsense").usageErr().errContains("unknown command")
}

// Every command must have the metadata the help output relies on, so a new
// command cannot be added with an empty usage line or no description.
func TestEveryCommandIsDocumented(t *testing.T) {
	for _, c := range Commands() {
		if c.Name == "" {
			t.Errorf("a command has no name")
		}
		if c.Brief == "" {
			t.Errorf("%s has no Brief", c.Name)
		}
		if c.Usage == "" {
			t.Errorf("%s has no Usage", c.Name)
		}
		if !strings.HasPrefix(c.Usage, c.Name) {
			t.Errorf("%s: usage %q should start with the command name", c.Name, c.Usage)
		}
		if c.Run == nil {
			t.Errorf("%s has no Run function", c.Name)
		}
	}
}

func TestCommandNamesAreUnique(t *testing.T) {
	seen := map[string]bool{}
	for _, c := range Commands() {
		if seen[c.Name] {
			t.Errorf("duplicate command name %q", c.Name)
		}
		seen[c.Name] = true
	}
}

// Every command must accept -h without running anything, so a user can
// always discover the flags safely -- including for destructive commands.
func TestHelpFlagNeverExecutes(t *testing.T) {
	for _, c := range Commands() {
		h := newHarness(t).withEndpoints(2)
		h.run(c.Name, "-h")
		if len(h.runner.calls) > 0 {
			t.Errorf("%s -h ran commands: %v", c.Name, h.runner.calls)
		}
	}
}

func TestUsageMentionsEveryCommand(t *testing.T) {
	var b bytes.Buffer
	Usage(&b)
	for _, c := range Commands() {
		if !strings.Contains(b.String(), c.Name) {
			t.Errorf("usage does not mention %q", c.Name)
		}
	}
}

// The JSON flag must produce parseable output for every command that can
// run without a live lab. A stray human-readable line would break any
// script consuming it.
func TestJSONOutputIsAlwaysValid(t *testing.T) {
	cases := []struct {
		name string
		args []string
	}{
		{"config", []string{"config"}},
		{"endpoints", []string{"endpoints"}},
		{"chaos actions", []string{"chaos", "actions"}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			r := newHarness(t).withEndpoints(2).asJSON().run(tc.args...).ok()
			decodeJSON(t, r.Out)
		})
	}
}
