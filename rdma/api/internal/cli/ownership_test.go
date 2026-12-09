package cli

import (
	"errors"
	"testing"
)

func TestMutationGuardStopsEveryCLIEntry(t *testing.T) {
	for _, args := range [][]string{{"bench"}, {"incast"}, {"tune", "qp"}, {"load", "start"}, {"load", "stop"}, {"impair", "clear"}, {"chaos", "kill-container", "rdma-a"}} {
		h := newHarness(t)
		h.runner.fail(errors.New("foreign resource"), "rdma-lab-guard")
		h.run(args...).failed().errContains("foreign resource")
		if len(h.runner.calls) != 1 {
			t.Fatalf("mutation escaped guard: %v", h.runner.calls)
		}
	}
}
func TestReadOnlyCLIBypassesMutationGuard(t *testing.T) {
	for _, args := range [][]string{{"load", "status"}, {"chaos", "actions"}, {"config"}, {"help", "bench"}} {
		h := newHarness(t)
		h.runner.fail(errors.New("foreign resource"), "rdma-lab-guard")
		h.run(args...).ok()
	}
}

func TestTrailingHelpCannotBypassGuardAndMutate(t *testing.T) {
	h := newHarness(t)
	h.runner.fail(errors.New("foreign resource"), "rdma-lab-guard")
	h.run("bench", "send", "--help").ok().contains("usage:")
	if len(h.runner.calls) != 0 {
		t.Fatalf("help executed commands: %v", h.runner.calls)
	}
}
