package lab

import (
	"context"
	"encoding/json"
	"fmt"
	"sort"
	"strings"
)

// Failure injection, and the queue-pair state that makes its effects legible.
//
// The reason this is worth a view of its own: a queue pair that exhausts its
// retry count goes to ERROR and stays there. Every subsequent post fails
// immediately and the application must destroy and rebuild the QP — there is
// no retransmit-and-carry-on the way TCP has. Watching a QP make that
// transition explains why RDMA applications need explicit reconnection logic
// far better than reading about it does.

// QueuePair is one QP as reported by `rdma resource show qp`.
type QueuePair struct {
	Device  string `json:"device"`
	QPN     int    `json:"qpn"`
	Type    string `json:"type"`  // RC, UD, ...
	State   string `json:"state"` // RESET INIT RTR RTS SQE ERR
	PID     int    `json:"pid,omitempty"`
	Process string `json:"process,omitempty"`

	// Healthy is true for a QP in a working state. RTS is the steady
	// state for a connected QP; INIT/RTR are transient during bring-up.
	Healthy bool `json:"healthy"`
}

// qpJSON matches `rdma -j resource show qp`. Field names vary a little
// across rdma-core versions, so unknown keys are simply ignored.
type qpJSON struct {
	IfName string `json:"ifname"`
	LQPN   int    `json:"lqpn"`
	Type   string `json:"type"`
	State  string `json:"state"`
	PID    int    `json:"pid"`
	Comm   string `json:"comm"`
}

// QueuePairs lists every QP in the lab.
//
// A QP only exists while some process holds it open, so an idle lab
// legitimately reports none. That is not an error state.
func (c *Collector) QueuePairs(ctx context.Context) []QueuePair {
	out, err := c.Runner.Run(ctx, "rdma", "-j", "resource", "show", "qp")
	if err != nil {
		return nil
	}
	var raw []qpJSON
	if err := json.Unmarshal(out, &raw); err != nil {
		return nil
	}
	qps := make([]QueuePair, 0, len(raw))
	for _, r := range raw {
		state := strings.ToUpper(r.State)
		qps = append(qps, QueuePair{
			Device:  r.IfName,
			QPN:     r.LQPN,
			Type:    strings.ToUpper(r.Type),
			State:   state,
			PID:     r.PID,
			Process: r.Comm,
			Healthy: state == "RTS" || state == "INIT" || state == "RTR",
		})
	}
	sort.Slice(qps, func(i, j int) bool {
		if qps[i].Device != qps[j].Device {
			return qps[i].Device < qps[j].Device
		}
		return qps[i].QPN < qps[j].QPN
	})
	return qps
}

// ChaosRequest asks for one deliberate failure.
type ChaosRequest struct {
	Action   string `json:"action"`   // see chaosActions
	Endpoint string `json:"endpoint"` // required except for "restore"
}

// ChaosResult reports what happened, including what the caller should now
// expect to see — the delay before a failure surfaces is often the point.
type ChaosResult struct {
	Action   string `json:"action"`
	Endpoint string `json:"endpoint,omitempty"`
	Applied  bool   `json:"applied"`
	Message  string `json:"message"`

	// Recoverable is false when restoring needs a full rdma-lab-up rather
	// than the paired inverse action, so the UI can warn before firing.
	Recoverable bool `json:"recoverable"`
}

var chaosActions = map[string]string{
	"kill-device": "Deletes the rxe device out from under any queue pairs using it. " +
		"They are torn down immediately and in-flight operations fail. " +
		"Models a NIC being yanked.",
	"kill-container": "Stops the container without closing its queue pairs. " +
		"The surviving peer gets no immediate error: it keeps retrying " +
		"until retry_exceeded_err trips, seconds later. That delay is why " +
		"RDMA failure detection is slower than a TCP reset.",
	"link-down": "Takes the veth down. Both endpoints stay alive but the path " +
		"is broken — the closest analogue to a cable pull or switch failure.",
	"link-up": "Brings the veth back. Queue pairs that already hit their retry " +
		"limit stay in ERROR: the path recovering does not recover them.",
	"restore": "Rebuilds the whole lab with rdma-lab-up.",
}

// ChaosActions describes the available failures, so the UI can render them
// with their explanations rather than hardcoding copy.
func ChaosActions() map[string]string { return chaosActions }

// Chaos injects one failure.
func (c *Collector) Chaos(ctx context.Context, req ChaosRequest) (*ChaosResult, error) {
	if c.Cfg.EndpointCount == 0 {
		c.Cfg = DefaultConfig()
	}
	help, known := chaosActions[req.Action]
	if !known {
		return nil, fmt.Errorf("unknown chaos action %q", req.Action)
	}

	res := &ChaosResult{Action: req.Action, Endpoint: req.Endpoint, Message: help}

	if req.Action == "restore" {
		if _, err := c.Runner.Run(ctx, "rdma-lab-up"); err != nil {
			return nil, fmt.Errorf("restore: %w", err)
		}
		res.Applied, res.Recoverable = true, true
		return res, nil
	}

	ep, err := findEndpoint(c.Cfg.Expected(), req.Endpoint, "")
	if err != nil {
		return nil, err
	}

	switch req.Action {
	case "kill-device":
		if _, err := c.Runner.Run(ctx, "rdma", "link", "del", ep.RxeDev); err != nil {
			return nil, fmt.Errorf("kill-device %s: %w", ep.RxeDev, err)
		}
		// The device is gone for good; only a rebuild brings it back.
		res.Recoverable = false

	case "kill-container":
		if _, err := c.Runner.Run(ctx, "docker", "kill", ep.Name); err != nil {
			return nil, fmt.Errorf("kill-container %s: %w", ep.Name, err)
		}
		res.Recoverable = false

	case "link-down":
		if _, err := c.Runner.Run(ctx, "ip", "link", "set", ep.Veth, "down"); err != nil {
			return nil, fmt.Errorf("link-down %s: %w", ep.Veth, err)
		}
		// link-up is the inverse, though QPs already in ERROR stay dead.
		res.Recoverable = true

	case "link-up":
		if _, err := c.Runner.Run(ctx, "ip", "link", "set", ep.Veth, "up"); err != nil {
			return nil, fmt.Errorf("link-up %s: %w", ep.Veth, err)
		}
		res.Recoverable = true
	}

	res.Applied = true
	return res, nil
}
