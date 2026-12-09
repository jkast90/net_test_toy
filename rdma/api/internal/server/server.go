// Package server exposes the lab over HTTP for the web UI.
//
// The agent runs as root inside the Lima VM. It is a lab tool on a private
// VM network with no authentication, so it binds loopback by default and
// must not be exposed beyond the host.
package server

import (
	"context"
	"encoding/json"
	"fmt"
	"log/slog"
	"net/http"
	"net/url"
	"sync"
	"time"

	"github.com/jeremykast/rdma-lab/api/internal/lab"
)

// Server holds the collector and the mutex that serializes runs.
type Server struct {
	Col *lab.Collector
	Log *slog.Logger

	// Optional runtime ownership preflight for mutating requests.
	CheckMutation func(context.Context) error

	// Exact browser origins permitted to reach this privileged agent.
	TrustedOrigins map[string]bool

	// Only one benchmark may run at a time: perftest servers bind fixed
	// ports, and two concurrent runs would silently contend and report
	// throughput that is a fraction of the real number.
	runMu   sync.Mutex
	running bool
}

func New(col *lab.Collector, log *slog.Logger) *Server {
	return &Server{Col: col, Log: log}
}

func (s *Server) Routes() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /api/health", s.handleHealth)
	mux.HandleFunc("GET /api/fabric", s.handleFabric)
	mux.HandleFunc("GET /api/config", s.handleConfig)
	mux.HandleFunc("POST /api/bench", s.handleBench)
	mux.HandleFunc("POST /api/incast", s.handleIncast)
	mux.HandleFunc("POST /api/impair", s.handleImpair)

	// Counters, load, chaos and tune. The lab package implemented these
	// before the HTTP layer exposed them; these routes close that gap.
	mux.HandleFunc("GET /api/counters", s.handleCounters)
	mux.HandleFunc("GET /api/counters/stream", s.handleCountersStream)
	mux.HandleFunc("POST /api/counters/reset", s.handleCountersReset)
	mux.HandleFunc("GET /api/counters/meta", s.handleCountersMeta)

	mux.HandleFunc("GET /api/load", s.handleLoadStatus)
	mux.HandleFunc("POST /api/load/start", s.handleLoadStart)
	mux.HandleFunc("POST /api/load/stop", s.handleLoadStop)

	mux.HandleFunc("GET /api/qp", s.handleQP)
	mux.HandleFunc("GET /api/chaos/actions", s.handleChaosActions)
	mux.HandleFunc("POST /api/chaos", s.handleChaos)

	mux.HandleFunc("GET /api/tune/knobs", s.handleTuneKnobs)
	mux.HandleFunc("POST /api/tune", s.handleTune)

	// The cEOS router, when the routed fabric is up. Reports its own
	// interface counters, ARP and routes, so the UI can show traffic
	// crossing a real switch rather than inferring it from the endpoints.
	mux.HandleFunc("GET /api/router", s.handleRouter)

	// ECN congestion signalling. Marking works here; the DCQCN reaction
	// does not exist on SoftRoCE, which is why CongestionState carries an
	// explicit Reacts:false rather than leaving it implied.
	mux.HandleFunc("GET /api/congestion", s.handleCongestion)
	mux.HandleFunc("POST /api/congestion/enable", s.handleCongestionEnable)
	mux.HandleFunc("POST /api/congestion/disable", s.handleCongestionDisable)
	return s.withOrigins(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method == http.MethodPost && s.CheckMutation != nil {
			ctx, cancel := context.WithTimeout(r.Context(), 10*time.Second)
			defer cancel()
			if err := s.CheckMutation(ctx); err != nil {
				writeErr(w, http.StatusConflict, fmt.Errorf("RDMA ownership preflight: %w", err))
				return
			}
		}
		mux.ServeHTTP(w, r)
	}))
}

// Browser authorization is checked before either preflight or mutation. Native
// clients without Origin remain supported; this is not network authentication.
func (s *Server) withOrigins(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		origin := r.Header.Get("Origin")
		if origin != "" {
			u, err := url.Parse(origin)
			if err != nil || u.Scheme != "http" && u.Scheme != "https" || u.Host == "" || u.User != nil || u.Path != "" || u.RawQuery != "" || u.Fragment != "" || !s.TrustedOrigins[origin] {
				writeErr(w, http.StatusForbidden, fmt.Errorf("browser origin is not trusted"))
				return
			}
			w.Header().Set("Access-Control-Allow-Origin", origin)
			w.Header().Set("Vary", "Origin")
			w.Header().Set("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
			w.Header().Set("Access-Control-Allow-Headers", "Content-Type")
		} else if r.Header.Get("Sec-Fetch-Site") == "cross-site" {
			writeErr(w, http.StatusForbidden, fmt.Errorf("cross-site browser request rejected"))
			return
		}
		if r.Method == http.MethodOptions {
			w.WriteHeader(http.StatusNoContent)
			return
		}
		next.ServeHTTP(w, r)
	})
}

func writeJSON(w http.ResponseWriter, code int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(code)
	if err := json.NewEncoder(w).Encode(v); err != nil {
		// The status line is already written, so this can only be logged.
		slog.Error("encoding response", "err", err)
	}
}

func writeErr(w http.ResponseWriter, code int, err error) {
	writeJSON(w, code, map[string]string{"error": err.Error()})
}

func (s *Server) handleHealth(w http.ResponseWriter, r *http.Request) {
	writeJSON(w, http.StatusOK, map[string]any{
		"ok": true, "time": time.Now().UTC().Format(time.RFC3339),
		"benchRunning": s.isRunning(),
	})
}

func (s *Server) handleConfig(w http.ResponseWriter, r *http.Request) {
	writeJSON(w, http.StatusOK, s.Col.Cfg)
}

func (s *Server) handleFabric(w http.ResponseWriter, r *http.Request) {
	ctx, cancel := context.WithTimeout(r.Context(), 30*time.Second)
	defer cancel()

	f, err := s.Col.Fabric(ctx)
	if err != nil {
		writeErr(w, http.StatusInternalServerError, err)
		return
	}
	writeJSON(w, http.StatusOK, f)
}

func (s *Server) isRunning() bool {
	s.runMu.Lock()
	defer s.runMu.Unlock()
	return s.running
}

// acquire claims the single run slot, or reports that one is in flight.
func (s *Server) acquire() bool {
	s.runMu.Lock()
	defer s.runMu.Unlock()
	if s.running {
		return false
	}
	s.running = true
	return true
}

func (s *Server) release() {
	s.runMu.Lock()
	s.running = false
	s.runMu.Unlock()
}

// handleBench runs one benchmark, streaming perftest output as SSE so the UI
// can show the run as it happens rather than only its summary.
func (s *Server) handleBench(w http.ResponseWriter, r *http.Request) {
	var req lab.BenchRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeErr(w, http.StatusBadRequest, fmt.Errorf("invalid request body: %w", err))
		return
	}
	if !s.acquire() {
		writeErr(w, http.StatusConflict, fmt.Errorf("a benchmark is already running"))
		return
	}
	defer s.release()

	// A benchmark outlives the client: -D 10 plus setup can exceed a
	// default browser idle timeout, so the run gets its own generous budget.
	ctx, cancel := context.WithTimeout(r.Context(), 10*time.Minute)
	defer cancel()

	st, ok := newStream(w)
	if !ok {
		writeErr(w, http.StatusInternalServerError, fmt.Errorf("streaming unsupported"))
		return
	}
	st.send("start", map[string]any{"mode": req.Mode, "server": req.Server, "client": req.Client})

	res, err := s.Col.Bench(ctx, req, func(line string) { st.send("line", map[string]string{"line": line}) })
	if err != nil {
		st.send("error", map[string]string{"error": err.Error()})
		return
	}
	st.send("result", res)
}

func (s *Server) handleIncast(w http.ResponseWriter, r *http.Request) {
	var req lab.IncastRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeErr(w, http.StatusBadRequest, fmt.Errorf("invalid request body: %w", err))
		return
	}
	if !s.acquire() {
		writeErr(w, http.StatusConflict, fmt.Errorf("a benchmark is already running"))
		return
	}
	defer s.release()

	ctx, cancel := context.WithTimeout(r.Context(), 10*time.Minute)
	defer cancel()

	st, ok := newStream(w)
	if !ok {
		writeErr(w, http.StatusInternalServerError, fmt.Errorf("streaming unsupported"))
		return
	}
	st.send("start", map[string]any{"receiver": req.Receiver, "duration": req.Duration})

	res, err := s.Col.Incast(ctx, req, func(line string) { st.send("line", map[string]string{"line": line}) })
	if err != nil {
		st.send("error", map[string]string{"error": err.Error()})
		return
	}
	st.send("result", res)
}

func (s *Server) handleImpair(w http.ResponseWriter, r *http.Request) {
	var req lab.ImpairRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeErr(w, http.StatusBadRequest, fmt.Errorf("invalid request body: %w", err))
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), 30*time.Second)
	defer cancel()

	applied, err := s.Col.Impair(ctx, req)
	if err != nil {
		writeErr(w, http.StatusBadRequest, err)
		return
	}
	s.Log.Info("impairment applied", "kind", req.Kind, "endpoints", applied)
	writeJSON(w, http.StatusOK, map[string]any{"applied": applied, "kind": req.Kind})
}
