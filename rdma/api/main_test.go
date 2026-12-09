package main

import (
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestStaticUIRewritesNamespacedAPI(t *testing.T) {
	var path string
	api := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { path = r.URL.Path; w.WriteHeader(204) })
	h := staticHandler(api, t.TempDir())
	for _, route := range []string{"/api/rdma/fabric", "/api/rdma/bench", "/api/rdma/counters/stream"} {
		req := httptest.NewRequest("GET", route, nil)
		rec := httptest.NewRecorder()
		h.ServeHTTP(rec, req)
		if rec.Code != 204 || path == route || req.URL.Path != route {
			t.Fatalf("bad prefix rewrite: %d %s", rec.Code, path)
		}
	}
}
