// Command rdma-lab-api serves the RDMA lab state and controls over HTTP.
//
// It runs on the Linux RDMA host as root, because reading rxe link state and
// applying tc qdiscs both require privilege. The integrated web UI reaches it
// through its private /api/rdma proxy.
//
//	rdma-lab-api -addr 127.0.0.1:8080
package main

import (
	"context"
	"errors"
	"flag"
	"log/slog"
	"net/http"
	"os"
	"os/signal"
	"strconv"
	"strings"
	"syscall"
	"time"

	"github.com/jeremykast/rdma-lab/api/internal/lab"
	"github.com/jeremykast/rdma-lab/api/internal/server"
)

func main() {
	var (
		origins   = flag.String("origins", "http://localhost:3000,http://127.0.0.1:3000", "comma-separated trusted UI origins")
		addr      = flag.String("addr", "127.0.0.1:8080", "listen address")
		endpoints = flag.Int("endpoints", 4, "number of lab endpoints (must match rdma_endpoint_count)")
		bridge    = flag.String("bridge", "rdma-br0", "bridge name")
		subnet    = flag.String("subnet", "10.55.0", "endpoint subnet prefix")
		staticDir = flag.String("static", "", "directory of built UI assets to serve (optional)")
	)
	flag.Parse()

	log := slog.New(slog.NewTextHandler(os.Stdout, &slog.HandlerOptions{Level: slog.LevelInfo}))

	col := &lab.Collector{
		Runner: lab.ExecRunner{},
		Cfg: lab.Config{
			EndpointCount: *endpoints,
			Subnet:        *subnet,
			SubnetCIDR:    24,
			Bridge:        *bridge,
		},
	}

	srv := server.New(col, log)
	srv.TrustedOrigins = map[string]bool{}
	for _, origin := range strings.Split(*origins, ",") {
		if origin = strings.TrimSpace(origin); origin != "" {
			srv.TrustedOrigins[origin] = true
		}
	}
	srv.CheckMutation = func(ctx context.Context) error {
		_, err := col.Runner.Run(ctx, "rdma-lab-guard", strconv.Itoa(*endpoints), *bridge, *subnet)
		return err
	}
	handler := srv.Routes()

	// Serving the built UI from the agent makes the lab reachable at a
	// single URL, with no separate web server to run.
	if *staticDir != "" {
		handler = staticHandler(handler, *staticDir)
		log.Info("serving UI", "dir", *staticDir)
	}

	httpSrv := &http.Server{
		Addr:    *addr,
		Handler: handler,
		// No WriteTimeout: benchmark responses stream for as long as the
		// run takes, and a write deadline would cut them off mid-run.
		ReadHeaderTimeout: 10 * time.Second,
	}

	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	go func() {
		log.Info("agent listening", "addr", *addr, "endpoints", *endpoints)
		if err := httpSrv.ListenAndServe(); err != nil && !errors.Is(err, http.ErrServerClosed) {
			log.Error("server failed", "err", err)
			os.Exit(1)
		}
	}()

	<-ctx.Done()
	log.Info("shutting down")

	shutdownCtx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	if err := httpSrv.Shutdown(shutdownCtx); err != nil {
		log.Error("shutdown", "err", err)
	}
}

// spaHandler serves static files, falling back to index.html so client-side
// routes resolve on a fresh page load.
func spaHandler(dir string) http.Handler {
	fs := http.FileServer(http.Dir(dir))
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if _, err := os.Stat(dir + r.URL.Path); err != nil && r.URL.Path != "/" {
			http.ServeFile(w, r, dir+"/index.html")
			return
		}
		fs.ServeHTTP(w, r)
	})
}

// The bundled UI uses the same API prefix under every serving mode.
func staticHandler(api http.Handler, dir string) http.Handler {
	mux := http.NewServeMux()
	mux.Handle("/api/rdma/", http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		request := r.Clone(r.Context())
		request.URL.Path = "/api" + strings.TrimPrefix(r.URL.Path, "/api/rdma")
		api.ServeHTTP(w, request)
	}))
	mux.Handle("/api/", api)
	mux.Handle("/", spaHandler(dir))
	return mux
}
