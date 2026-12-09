package server

import (
	"encoding/json"
	"fmt"
	"net/http"
)

// stream writes Server-Sent Events. SSE rather than WebSockets because the
// traffic is one-directional (agent -> UI) and SSE needs no handshake, no
// extra dependency, and reconnects on its own.
type stream struct {
	w  http.ResponseWriter
	fl http.Flusher
}

func newStream(w http.ResponseWriter) (*stream, bool) {
	fl, ok := w.(http.Flusher)
	if !ok {
		return nil, false
	}
	h := w.Header()
	h.Set("Content-Type", "text/event-stream")
	h.Set("Cache-Control", "no-cache")
	h.Set("Connection", "keep-alive")
	// Without this, a reverse proxy may buffer the whole response and the
	// UI sees nothing until the run finishes — defeating the point.
	h.Set("X-Accel-Buffering", "no")
	w.WriteHeader(http.StatusOK)
	fl.Flush()
	return &stream{w: w, fl: fl}, true
}

// send emits one named event. Encoding failures are dropped: the response is
// already streaming, so there is no way to signal an error to the client.
func (s *stream) send(event string, payload any) {
	b, err := json.Marshal(payload)
	if err != nil {
		return
	}
	fmt.Fprintf(s.w, "event: %s\ndata: %s\n\n", event, b)
	s.fl.Flush()
}
