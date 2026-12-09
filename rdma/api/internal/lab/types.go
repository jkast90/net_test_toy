// Package lab reads and manipulates the state of the RDMA lab.
//
// Everything here runs on the Linux host, where the rxe devices, the veth
// pairs and the endpoint containers actually live. The types in this file
// are the wire contract with the web UI; make rdma-types regenerates
// ui-net-test-toy/ui/src/rdma/types.gen.ts.
package lab

// Health is a coarse rollup used for coloring nodes in the UI. Deriving it
// on this side keeps the color logic in one place rather than duplicating
// the "what counts as broken" rules in TypeScript.
type Health string

const (
	HealthUp       Health = "up"
	HealthDegraded Health = "degraded"
	HealthDown     Health = "down"
)

// Endpoint is one lab endpoint: a container, the veth it sends over, and
// the SoftRoCE device bound to that veth. The three are separate objects in
// the kernel but a single unit conceptually, so the UI gets them together.
type Endpoint struct {
	Name   string `json:"name"`   // container name, e.g. rdma-a
	IP     string `json:"ip"`     // 10.55.0.1
	Veth   string `json:"veth"`   // rxe-veth-a
	RxeDev string `json:"rxeDev"` // rxe_a

	// Link state, from `rdma link show`.
	LinkState     string `json:"linkState"`     // ACTIVE / DOWN / ""
	PhysicalState string `json:"physicalState"` // LINK_UP / ""
	PortState     string `json:"portState"`     // PORT_ACTIVE, from ibv_devinfo
	ActiveMTU     int    `json:"activeMtu"`     // negotiated RDMA path MTU

	// Netdev state, from `ip -j addr`.
	NetdevUP bool `json:"netdevUp"`
	MTU      int  `json:"mtu"`

	// Container state, from `docker ps`.
	ContainerRunning bool   `json:"containerRunning"`
	ContainerStatus  string `json:"containerStatus"`

	// Impairment currently applied to this endpoint's veth, if any.
	Impairment *Impairment `json:"impairment,omitempty"`

	Health Health `json:"health"`
}

// Impairment is a netem qdisc translated into the fields the UI shows. A
// nil *Impairment means the link is clean (netem absent, or a plain
// noqueue/pfifo_fast qdisc).
type Impairment struct {
	Kind       string  `json:"kind"`               // netem, tbf, ...
	LossPct    float64 `json:"lossPct,omitempty"`  // percent
	DelayMs    float64 `json:"delayMs,omitempty"`  // milliseconds
	JitterMs   float64 `json:"jitterMs,omitempty"` // milliseconds
	ReorderPct float64 `json:"reorderPct,omitempty"`
	Rate       string  `json:"rate,omitempty"` // e.g. "100Mbit"
	Raw        string  `json:"raw"`            // full `tc qdisc show` line
}

// Fabric is the whole lab in one object: the shared L2 segment, every
// endpoint on it, and the kernel-level preconditions RoCE-over-veth needs.
// This is what GET /api/fabric returns and what the topology view draws.
type Fabric struct {
	Bridge      string     `json:"bridge"`
	BridgeUp    bool       `json:"bridgeUp"`
	Subnet      string     `json:"subnet"` // 10.55.0.0/24
	Endpoints   []Endpoint `json:"endpoints"`
	Modules     []Module   `json:"modules"`
	Sysctls     []Sysctl   `json:"sysctls"`
	Health      Health     `json:"health"`
	Warnings    []string   `json:"warnings"`
	CollectedAt string     `json:"collectedAt"` // RFC3339
}

// Module is a kernel module the lab depends on. rdma_rxe is the one that
// matters; the rest come along with it and are shown for context.
type Module struct {
	Name     string `json:"name"`
	Loaded   bool   `json:"loaded"`
	Size     int    `json:"size"`
	UsedBy   int    `json:"usedBy"`
	Required bool   `json:"required"`
}

// Sysctl is one of the settings RoCE between local endpoints depends on.
// accept_local=1 and rp_filter=0 are not optional: without them the kernel
// drops RoCE packets whose source address is also local, which is every
// packet in this lab.
type Sysctl struct {
	Key      string `json:"key"`
	Value    string `json:"value"`
	Expected string `json:"expected"`
	OK       bool   `json:"ok"`
}
