package lab

import (
	"context"
	"encoding/json"
	"fmt"
	"sort"
	"strings"
)

// The routed fabric: two RDMA subnets with a real Arista cEOS switch
// between them, rather than the flat bridge the default lab builds.
//
// This exists because a flat L2 segment hides the half of RoCEv2 that only
// matters across subnets. RoCEv2 encapsulates in UDP/IP precisely so it can
// be routed — that is the whole reason it replaced RoCEv1's raw-Ethernet
// framing — and none of that is exercised until a router is in the path.
//
// Measured here: ~0.18 Gb/s across cEOS, against ~4 Gb/s on the flat bridge
// and ~3.9 Gb/s through a plain kernel-router namespace. cEOS forwards in
// userspace, so that gap is the software dataplane, not a misconfiguration.
// The value is real EOS routing, ARP and per-interface counters, not speed.

// RouterInterface is one cEOS port: its L3 config and its counters.
type RouterInterface struct {
	Name      string `json:"name"`      // Ethernet1
	IPAddress string `json:"ipAddress"` // 10.60.1.2/24
	LineProto string `json:"lineProtocol"`
	Status    string `json:"status"`
	MTU       int    `json:"mtu"`

	InOctets   int64 `json:"inOctets"`
	InUcast    int64 `json:"inUcastPkts"`
	InDiscards int64 `json:"inDiscards"`
	InErrors   int64 `json:"inErrors"`

	OutOctets   int64 `json:"outOctets"`
	OutUcast    int64 `json:"outUcastPkts"`
	OutDiscards int64 `json:"outDiscards"`
	OutErrors   int64 `json:"outErrors"`
}

// RouterNeighbor is one ARP entry, which is how you tell the switch has
// actually seen both endpoints rather than merely being configured.
type RouterNeighbor struct {
	Address   string `json:"address"`
	HWAddress string `json:"hwAddress"`
	Interface string `json:"interface"`
	AgeSec    int    `json:"ageSec"`
}

// RouterState is what GET /api/router returns.
type RouterState struct {
	// Present is false when the cEOS image was never imported; Running is
	// false when it is imported but the topology is down. The UI wants to
	// tell those apart: one needs `sudo docker import /path/to/ceos.tar ceosimage:4.35.1F`, the other
	// `sudo rdma-lab-routed up`.
	Present bool `json:"present"`
	Running bool `json:"running"`

	Container string `json:"container,omitempty"`
	Image     string `json:"image,omitempty"`
	Version   string `json:"version,omitempty"` // EOS software version
	Arch      string `json:"arch,omitempty"`
	ModelName string `json:"modelName,omitempty"`

	Interfaces []RouterInterface `json:"interfaces,omitempty"`
	Neighbors  []RouterNeighbor  `json:"neighbors,omitempty"`
	Routes     []string          `json:"routes,omitempty"`

	// Message explains an empty state, so the UI does not have to infer it.
	Message     string `json:"message,omitempty"`
	CollectedAt string `json:"collectedAt"`
}

// DefaultRouterContainer matches ceos_router in ansible/rdma-host.yml.
const DefaultRouterContainer = "ceos-rtr"

// eosCounters mirrors `show interfaces <x> counters | json`.
type eosCounters struct {
	Interfaces map[string]struct {
		InOctets     int64 `json:"inOctets"`
		InUcastPkts  int64 `json:"inUcastPkts"`
		InDiscards   int64 `json:"inDiscards"`
		TotalInErr   int64 `json:"totalInErrors"`
		OutOctets    int64 `json:"outOctets"`
		OutUcastPkts int64 `json:"outUcastPkts"`
		OutDiscards  int64 `json:"outDiscards"`
		TotalOutErr  int64 `json:"totalOutErrors"`
	} `json:"interfaces"`
}

// eosIPInterfaces mirrors `show ip interface brief | json`.
type eosIPInterfaces struct {
	Interfaces map[string]struct {
		LineProtocolStatus string `json:"lineProtocolStatus"`
		InterfaceStatus    string `json:"interfaceStatus"`
		MTU                int    `json:"mtu"`
		InterfaceAddress   struct {
			IPAddr struct {
				Address string `json:"address"`
				MaskLen int    `json:"maskLen"`
			} `json:"ipAddr"`
		} `json:"interfaceAddress"`
	} `json:"interfaces"`
}

// eosARP mirrors `show ip arp | json`.
type eosARP struct {
	IPV4Neighbors []struct {
		Address   string  `json:"address"`
		HWAddress string  `json:"hwAddress"`
		Interface string  `json:"interface"`
		Age       float64 `json:"age"`
	} `json:"ipV4Neighbors"`
}

// eosVersion mirrors `show version | json`.
type eosVersion struct {
	ModelName string `json:"modelName"`
	Version   string `json:"version"`
	Arch      string `json:"architecture"`
}

// eos runs one EOS command and returns its JSON.
//
// The `| json` pipe modifier is how EOS emits structured output; this
// build's Cli has no -j flag, and `docker cp`ing a config file lands it
// where Cli cannot read it, so this is the reliable path.
func (c *Collector) eos(ctx context.Context, container, cmd string, into any) error {
	out, err := c.Runner.Run(ctx, "docker", "exec", container,
		"Cli", "-p", "15", "-c", cmd+" | json")
	if err != nil {
		return err
	}
	// EOS prepends the echoed command on some builds; start at the JSON.
	if i := strings.IndexByte(string(out), '{'); i > 0 {
		out = out[i:]
	}
	return json.Unmarshal(out, into)
}

// Router reports the state of the cEOS router, if there is one.
func (c *Collector) Router(ctx context.Context) *RouterState {
	name := DefaultRouterContainer
	st := &RouterState{Container: name, CollectedAt: nowRFC3339()}

	// Is the image even here? Distinguishing "never imported" from "not
	// running" saves the user guessing which command they need.
	if out, err := c.Runner.Run(ctx, "docker", "images", "--format", "{{.Repository}}:{{.Tag}}"); err == nil {
		if strings.Contains(strings.ToLower(string(out)), "ceos") {
			st.Present = true
		}
	}
	if !st.Present {
		st.Message = "cEOS image not imported — run: sudo docker import /path/to/ceos.tar ceosimage:4.35.1F"
		return st
	}

	if out, err := c.Runner.Run(ctx, "docker", "inspect", "-f", "{{.State.Running}}", name); err != nil || strings.TrimSpace(string(out)) != "true" {
		st.Message = "router not running — run: sudo rdma-lab-routed up"
		return st
	}
	st.Running = true

	var ver eosVersion
	if err := c.eos(ctx, name, "show version", &ver); err == nil {
		st.Version, st.Arch, st.ModelName = ver.Version, ver.Arch, ver.ModelName
	} else {
		// The container can be up for ~30s before EOS answers.
		st.Message = "router is starting; EOS is not answering yet"
		return st
	}

	st.Interfaces = c.routerInterfaces(ctx, name)
	st.Neighbors = c.routerNeighbors(ctx, name)
	st.Routes = c.routerRoutes(ctx, name)
	return st
}

func (c *Collector) routerInterfaces(ctx context.Context, name string) []RouterInterface {
	var ipi eosIPInterfaces
	if err := c.eos(ctx, name, "show ip interface brief", &ipi); err != nil {
		return nil
	}
	var ctrs eosCounters
	// Counters are a separate command; a failure here should still leave
	// the L3 view usable.
	_ = c.eos(ctx, name, "show interfaces counters", &ctrs)

	out := make([]RouterInterface, 0, len(ipi.Interfaces))
	for iface, v := range ipi.Interfaces {
		ri := RouterInterface{
			Name:      iface,
			LineProto: v.LineProtocolStatus,
			Status:    v.InterfaceStatus,
			MTU:       v.MTU,
		}
		if a := v.InterfaceAddress.IPAddr.Address; a != "" && a != "0.0.0.0" {
			ri.IPAddress = fmt.Sprintf("%s/%d", a, v.InterfaceAddress.IPAddr.MaskLen)
		}
		if cv, ok := ctrs.Interfaces[iface]; ok {
			ri.InOctets, ri.InUcast = cv.InOctets, cv.InUcastPkts
			ri.InDiscards, ri.InErrors = cv.InDiscards, cv.TotalInErr
			ri.OutOctets, ri.OutUcast = cv.OutOctets, cv.OutUcastPkts
			ri.OutDiscards, ri.OutErrors = cv.OutDiscards, cv.TotalOutErr
		}
		out = append(out, ri)
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Name < out[j].Name })
	return out
}

func (c *Collector) routerNeighbors(ctx context.Context, name string) []RouterNeighbor {
	var arp eosARP
	if err := c.eos(ctx, name, "show ip arp", &arp); err != nil {
		return nil
	}
	out := make([]RouterNeighbor, 0, len(arp.IPV4Neighbors))
	for _, n := range arp.IPV4Neighbors {
		out = append(out, RouterNeighbor{
			Address:   n.Address,
			HWAddress: n.HWAddress,
			Interface: n.Interface,
			AgeSec:    int(n.Age),
		})
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Address < out[j].Address })
	return out
}

// routerRoutes returns the configured prefixes. The full route table has a
// lot of structure the UI does not need; the prefixes are enough to show
// that both subnets are known.
func (c *Collector) routerRoutes(ctx context.Context, name string) []string {
	var rt struct {
		VRFs map[string]struct {
			Routes map[string]struct {
				RouteType string `json:"routeType"`
			} `json:"routes"`
		} `json:"vrfs"`
	}
	if err := c.eos(ctx, name, "show ip route", &rt); err != nil {
		return nil
	}
	var out []string
	for _, vrf := range rt.VRFs {
		for prefix, r := range vrf.Routes {
			out = append(out, fmt.Sprintf("%s (%s)", prefix, r.RouteType))
		}
	}
	sort.Strings(out)
	return out
}
