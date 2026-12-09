package server

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"time"

	"github.com/jeremykast/rdma-lab/api/internal/lab"
)

// Handlers for the counters, load, chaos and tune capabilities.
//
// Separated from server.go so the original fabric/bench/impair surface stays
// readable; the routes for these are registered alongside the others.

// ---------------------------------------------------------------- counters

// handleCounters returns one sample, with deltas against the previous call.
//
// Deltas are what a UI actually wants: the raw values are cumulative for the
// lifetime of the rxe device and are large and uninformative on their own.
func (s *Server) handleCounters(w http.ResponseWriter, r *http.Request) {
	ctx, cancel := context.WithTimeout(r.Context(), 10*time.Second)
	defer cancel()
	writeJSON(w, http.StatusOK, s.Col.Counters(ctx))
}

// handleCountersMeta describes each counter, so the UI can explain what it
// is graphing without duplicating the text.
func (s *Server) handleCountersMeta(w http.ResponseWriter, r *http.Request) {
	writeJSON(w, http.StatusOK, lab.CounterMetadata())
}

// handleCountersReset drops the delta baseline. The counters themselves
// cannot be zeroed without recreating the rxe device, so this only affects
// what subsequent deltas are measured from.
func (s *Server) handleCountersReset(w http.ResponseWriter, r *http.Request) {
	s.Col.ResetCounters()
	writeJSON(w, http.StatusOK, map[string]bool{"reset": true})
}

// countersStreamInterval is how often the stream samples. One second is fast
// enough to see impairment take effect and slow enough that reading a dozen
// sysfs files per endpoint stays negligible.
const countersStreamInterval = time.Second

// handleCountersStream pushes a sample every second for as long as the
// client stays connected.
//
// This is the endpoint that makes impairment legible: with load running,
// injecting 1% loss moves out_of_seq_request and rcvd_seq_err off zero
// within a second or two, and the chart shows the cause next to the effect.
func (s *Server) handleCountersStream(w http.ResponseWriter, r *http.Request) {
	st, ok := newStream(w)
	if !ok {
		writeErr(w, http.StatusInternalServerError, fmt.Errorf("streaming unsupported"))
		return
	}
	ctx := r.Context()

	// The first sample carries no deltas; send it anyway so the client has
	// values to render immediately rather than a blank chart for a second.
	st.send("counters", s.Col.Counters(ctx))

	tick := time.NewTicker(countersStreamInterval)
	defer tick.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-tick.C:
			st.send("counters", s.Col.Counters(ctx))
		}
	}
}

// -------------------------------------------------------------------- load

func (s *Server) handleLoadStatus(w http.ResponseWriter, r *http.Request) {
	ctx, cancel := context.WithTimeout(r.Context(), 15*time.Second)
	defer cancel()
	writeJSON(w, http.StatusOK, s.Col.LoadStatus(ctx))
}

// handleLoadStart brings up continuous traffic.
//
// Load deliberately does not take the single run slot that bench and incast
// share: the whole point is to leave traffic running while other things
// happen to the fabric.
func (s *Server) handleLoadStart(w http.ResponseWriter, r *http.Request) {
	var req lab.LoadRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeErr(w, http.StatusBadRequest, fmt.Errorf("invalid request body: %w", err))
		return
	}
	// Starting a flow per endpoint pair includes a settle delay each, so
	// give this more room than a plain status call.
	ctx, cancel := context.WithTimeout(r.Context(), 2*time.Minute)
	defer cancel()

	st, err := s.Col.StartLoad(ctx, req)
	if err != nil {
		writeErr(w, http.StatusBadRequest, err)
		return
	}
	writeJSON(w, http.StatusOK, st)
}

func (s *Server) handleLoadStop(w http.ResponseWriter, r *http.Request) {
	ctx, cancel := context.WithTimeout(r.Context(), time.Minute)
	defer cancel()
	writeJSON(w, http.StatusOK, s.Col.StopLoad(ctx))
}

// ------------------------------------------------------------------- chaos

func (s *Server) handleQP(w http.ResponseWriter, r *http.Request) {
	ctx, cancel := context.WithTimeout(r.Context(), 15*time.Second)
	defer cancel()

	// An idle lab has no queue pairs at all, which is a legitimate state
	// rather than an error. Return an empty array, not null, so the client
	// can render it without a nil check.
	qps := s.Col.QueuePairs(ctx)
	if qps == nil {
		qps = []lab.QueuePair{}
	}
	writeJSON(w, http.StatusOK, qps)
}

// handleChaosActions lists the failures and what each one models, so the UI
// can render the explanations rather than hardcoding them.
func (s *Server) handleChaosActions(w http.ResponseWriter, r *http.Request) {
	writeJSON(w, http.StatusOK, lab.ChaosActions())
}

// handleChaos injects one deliberate failure.
//
// These are destructive: kill-device and kill-container need a full
// rdma-lab-up to undo, which the response flags via Recoverable so the UI
// can confirm before firing.
func (s *Server) handleChaos(w http.ResponseWriter, r *http.Request) {
	var req lab.ChaosRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeErr(w, http.StatusBadRequest, fmt.Errorf("invalid request body: %w", err))
		return
	}
	// restore runs rdma-lab-up, which rebuilds every container.
	ctx, cancel := context.WithTimeout(r.Context(), 5*time.Minute)
	defer cancel()

	res, err := s.Col.Chaos(ctx, req)
	if err != nil {
		writeErr(w, http.StatusBadRequest, err)
		return
	}
	writeJSON(w, http.StatusOK, res)
}

// ------------------------------------------------------------------ router

// handleRouter reports the cEOS switch when the routed fabric is up.
//
// The response distinguishes "image never imported" from "imported but not
// running" via Present/Running, because the two need different commands
// (sudo docker import /path/to/ceos.tar ceosimage:4.35.1F vs sudo rdma-lab-routed up) and the UI should say which.
//
// Counters come from EOS itself rather than from the host side of the
// veth, so they are proof the traffic actually crossed the switch.
func (s *Server) handleRouter(w http.ResponseWriter, r *http.Request) {
	// EOS commands go through docker exec and are not fast.
	ctx, cancel := context.WithTimeout(r.Context(), 30*time.Second)
	defer cancel()
	writeJSON(w, http.StatusOK, s.Col.Router(ctx))
}

// -------------------------------------------------------------- congestion

// handleCongestion reports whether ECN signalling is on, and how many
// packets have been marked CE rather than dropped.
//
// The state carries Reacts:false deliberately. A UI showing the marked
// counter climb should say plainly that nothing acts on those marks — the
// DCQCN reaction lives in NIC firmware SoftRoCE does not have — or it
// implies a feedback loop that is not there.
func (s *Server) handleCongestion(w http.ResponseWriter, r *http.Request) {
	ctx, cancel := context.WithTimeout(r.Context(), 15*time.Second)
	defer cancel()
	writeJSON(w, http.StatusOK, s.Col.Congestion(ctx))
}

// handleCongestionEnable marks RoCE traffic ECN-capable and installs a RED
// qdisc behind a shaper on every endpoint link.
//
// The shaper is not incidental: RED only marks once a queue forms, and an
// unshaped veth never backs up, so without it nothing would ever be marked.
func (s *Server) handleCongestionEnable(w http.ResponseWriter, r *http.Request) {
	var req lab.CongestionRequest
	// An empty body is a valid request meaning "use the default rate".
	if r.ContentLength > 0 {
		if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
			writeErr(w, http.StatusBadRequest, fmt.Errorf("invalid request body: %w", err))
			return
		}
	}
	ctx, cancel := context.WithTimeout(r.Context(), time.Minute)
	defer cancel()

	st, err := s.Col.EnableCongestion(ctx, req)
	if err != nil {
		writeErr(w, http.StatusBadRequest, err)
		return
	}
	writeJSON(w, http.StatusOK, st)
}

func (s *Server) handleCongestionDisable(w http.ResponseWriter, r *http.Request) {
	ctx, cancel := context.WithTimeout(r.Context(), time.Minute)
	defer cancel()
	writeJSON(w, http.StatusOK, s.Col.DisableCongestion(ctx))
}

// -------------------------------------------------------------------- tune

func (s *Server) handleTuneKnobs(w http.ResponseWriter, r *http.Request) {
	writeJSON(w, http.StatusOK, lab.TuneKnobs())
}

// handleTune runs a sweep, streaming each point as it completes.
//
// A sweep is several benchmarks back to back — the size sweep is eight — so
// per-point progress matters more here than for a single run.
func (s *Server) handleTune(w http.ResponseWriter, r *http.Request) {
	var req lab.TuneRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeErr(w, http.StatusBadRequest, fmt.Errorf("invalid request body: %w", err))
		return
	}
	// A sweep is a series of benchmarks, so it takes the same single run
	// slot: overlapping perftest runs interfere with each other's numbers.
	if !s.acquire() {
		writeErr(w, http.StatusConflict, fmt.Errorf("a benchmark is already running"))
		return
	}
	defer s.release()

	// Eight points at five seconds each, plus per-point setup, comfortably
	// exceeds the ten minutes a single bench gets.
	ctx, cancel := context.WithTimeout(r.Context(), 30*time.Minute)
	defer cancel()

	st, ok := newStream(w)
	if !ok {
		writeErr(w, http.StatusInternalServerError, fmt.Errorf("streaming unsupported"))
		return
	}
	st.send("start", map[string]any{
		"knob": req.Knob, "server": req.Server, "client": req.Client,
	})

	res, err := s.Col.Tune(ctx, req, func(p lab.SweepPoint) { st.send("point", p) })
	if err != nil {
		st.send("error", map[string]string{"error": err.Error()})
		return
	}
	st.send("result", res)
}
