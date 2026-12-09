package cli

import (
	"encoding/json"
	"errors"
	"strings"
	"testing"
)

// Fixtures are trimmed but structurally faithful copies of what the real
// tools emit in the VM. Where a shape is easy to get wrong the comment says
// what the real thing does, so a fixture that drifts is recognisable.

// rdma -j link show. Note physical_state and the netdev backref.
const fxRDMALinks = `[
  {"ifindex":0,"ifname":"rxe_a","port":1,"state":"ACTIVE","physical_state":"LINK_UP","netdev":"rxe-veth-a"},
  {"ifindex":1,"ifname":"rxe_b","port":1,"state":"ACTIVE","physical_state":"LINK_UP","netdev":"rxe-veth-b"},
  {"ifindex":2,"ifname":"rxe_c","port":1,"state":"ACTIVE","physical_state":"LINK_UP","netdev":"rxe-veth-c"},
  {"ifindex":3,"ifname":"rxe_d","port":1,"state":"ACTIVE","physical_state":"LINK_UP","netdev":"rxe-veth-d"}
]`

// One device down, as after `chaos link-down`.
const fxRDMALinksOneDown = `[
  {"ifindex":0,"ifname":"rxe_a","port":1,"state":"ACTIVE","physical_state":"LINK_UP","netdev":"rxe-veth-a"},
  {"ifindex":1,"ifname":"rxe_b","port":1,"state":"DOWN","physical_state":"DISABLED","netdev":"rxe-veth-b"},
  {"ifindex":2,"ifname":"rxe_c","port":1,"state":"ACTIVE","physical_state":"LINK_UP","netdev":"rxe-veth-c"},
  {"ifindex":3,"ifname":"rxe_d","port":1,"state":"ACTIVE","physical_state":"LINK_UP","netdev":"rxe-veth-d"}
]`

// ip -j link show rdma-br0, read separately from the addr dump above.
const fxBridgeUp = `[{"ifindex":4,"ifname":"rdma-br0","mtu":1500,"operstate":"UP"}]`

const fxBridgeDown = `[{"ifindex":4,"ifname":"rdma-br0","mtu":1500,"operstate":"DOWN"}]`

// ip -j addr show.
const fxNetdevs = `[
  {"ifindex":1,"ifname":"lo","mtu":65536,"operstate":"UNKNOWN"},
  {"ifindex":4,"ifname":"rdma-br0","mtu":1500,"operstate":"UP"},
  {"ifindex":5,"ifname":"rxe-veth-a","mtu":1500,"operstate":"UP"},
  {"ifindex":6,"ifname":"rxe-veth-b","mtu":1500,"operstate":"UP"},
  {"ifindex":7,"ifname":"rxe-veth-c","mtu":1500,"operstate":"UP"},
  {"ifindex":8,"ifname":"rxe-veth-d","mtu":1500,"operstate":"UP"}
]`

// docker ps --format '{{json .}}' emits one object PER LINE. The whole
// output is deliberately not a valid JSON document; parsing it as one is a
// mistake this fixture exists to catch.
const fxContainers = `{"Names":"rdma-a","State":"running","Status":"Up 2 minutes"}
{"Names":"rdma-b","State":"running","Status":"Up 2 minutes"}
{"Names":"rdma-c","State":"running","Status":"Up 2 minutes"}
{"Names":"rdma-d","State":"running","Status":"Up 2 minutes"}`

const fxContainersOneDead = `{"Names":"rdma-a","State":"running","Status":"Up 2 minutes"}
{"Names":"rdma-b","State":"exited","Status":"Exited (137) 5 seconds ago"}
{"Names":"rdma-c","State":"running","Status":"Up 2 minutes"}
{"Names":"rdma-d","State":"running","Status":"Up 2 minutes"}`

const fxLsmod = `Module                  Size  Used by
rdma_rxe              196608  0
ib_uverbs             184320  2 rdma_rxe
ib_core               450560  2 rdma_rxe,ib_uverbs
`

// ibv_devinfo -d <dev>. The two fields read are state and active_mtu.
const fxDevinfo = `hca_id: rxe_a
	transport:			InfiniBand (0)
	fw_ver:				0.0.0
		port:	1
			state:			PORT_ACTIVE (4)
			max_mtu:		4096 (5)
			active_mtu:		1024 (3)
			sm_lid:			0
`

// tc -j qdisc show dev <veth>: a clean link.
const fxQdiscClean = `[{"kind":"noqueue","handle":"0:","root":true,"options":{}}]`

// netem with 1% loss.
const fxQdiscLoss = `[{"kind":"netem","handle":"8001:","root":true,"options":{"limit":1000,"loss":{"random":{"loss":1.0}}}}]`

// rdma -j resource show qp. State is the field that matters: RTS healthy,
// ERR dead and unrecoverable without a rebuild.
const fxQP = `[
  {"ifindex":0,"ifname":"rxe_a","lqpn":17,"type":"RC","state":"RTS","pid":1234,"comm":"ib_send_bw"},
  {"ifindex":1,"ifname":"rxe_b","lqpn":18,"type":"RC","state":"RTS","pid":1240,"comm":"ib_send_bw"}
]`

const fxQPError = `[
  {"ifindex":0,"ifname":"rxe_a","lqpn":17,"type":"RC","state":"ERR","pid":1234,"comm":"ib_send_bw"},
  {"ifindex":1,"ifname":"rxe_b","lqpn":18,"type":"RC","state":"RTS","pid":1240,"comm":"ib_send_bw"}
]`

// ib_send_bw --report_gbits. The summary is the one row of pure numbers:
// bytes, iterations, peak BW, average BW, message rate.
const fxBenchBW = `---------------------------------------------------------------------------------------
                    Send BW Test
 Dual-port       : OFF		Device         : rxe_a
 Number of qps   : 1		Transport type : IB
 TX depth        : 128
 CQ Moderation   : 100
 Mtu             : 1024[B]
 Link type       : Ethernet
 GID index       : 1
 Max inline data : 0[B]
 rdma_cm QPs	 : OFF
 Data ex. method : Ethernet
---------------------------------------------------------------------------------------
 local address: LID 0000 QPN 0x0011 PSN 0x5f3c1a
 remote address: LID 0000 QPN 0x0012 PSN 0x8a2b3d
---------------------------------------------------------------------------------------
 #bytes     #iterations    BW peak[Gb/sec]    BW average[Gb/sec]   MsgRate[Mpps]
 65536      160000           3.62               3.58   		   0.006829
---------------------------------------------------------------------------------------
`

// ib_send_lat. Same leading columns, different meaning after the third:
// t_min, t_max, t_typical, then percentiles.
const fxBenchLat = `---------------------------------------------------------------------------------------
                    Send Latency Test
 Mtu             : 1024[B]
 GID index       : 1
---------------------------------------------------------------------------------------
 #bytes #iterations    t_min[usec]    t_max[usec]  t_typical[usec]    t_avg[usec]    t_stdev[usec]   99% percentile[usec]   99.9% percentile[usec]
 2       1000          16.85          89.42        18.20              19.03          2.11            27.55                  89.42
---------------------------------------------------------------------------------------
`

// A run that failed to connect. perftest exits nonzero and prints this.
const fxBenchFailed = ` Unable to read from socket/rdma_cm
 Unable to init the socket connection
`

// decodeJSON parses stdout and fails the test if it is not valid JSON.
// Every -json path routes through this, so a command that prints a stray
// human-readable line into JSON output gets caught.
func decodeJSON(t *testing.T, s string) any {
	t.Helper()
	var v any
	if err := json.NewDecoder(strings.NewReader(s)).Decode(&v); err != nil {
		t.Fatalf("output is not valid JSON: %v\n--- output ---\n%s", err, s)
	}
	return v
}

// jsonField walks a decoded JSON object by key path, failing if a key is
// missing. Keeps the assertions readable: jsonField(t, v, "endpoints", "0", "name").
func jsonField(t *testing.T, v any, path ...string) any {
	t.Helper()
	cur := v
	for i, p := range path {
		switch c := cur.(type) {
		case map[string]any:
			next, ok := c[p]
			if !ok {
				t.Fatalf("no key %q at path %v", p, path[:i])
			}
			cur = next
		case []any:
			idx := 0
			if _, err := fmtSscan(p, &idx); err != nil {
				t.Fatalf("path element %q is not an array index", p)
			}
			if idx >= len(c) {
				t.Fatalf("index %d out of range (len %d) at path %v", idx, len(c), path[:i])
			}
			cur = c[idx]
		default:
			t.Fatalf("cannot descend into %T at path %v", cur, path[:i])
		}
	}
	return cur
}

func fmtSscan(s string, v *int) (int, error) {
	n := 0
	for _, r := range s {
		if r < '0' || r > '9' {
			return 0, errNotAnInt
		}
		n = n*10 + int(r-'0')
	}
	*v = n
	return 1, nil
}

var errNotAnInt = errors.New("not an integer")

// The impairment reader makes TWO calls per veth: `tc qdisc show dev X`
// for the human-readable line, and `tc -j qdisc show dev X` for the
// structured view. Older iproute2 omits netem options from the JSON, so
// the text line is the fallback -- these fixtures pair a bare JSON object
// with a text line that still carries the values.
const fxQdiscTextLoss = `qdisc netem 8001: root refcnt 2 limit 1000 loss 2.5%`
const fxQdiscTextDelay = `qdisc netem 8001: root refcnt 2 limit 1000 delay 10ms  2ms`
const fxQdiscTextDelaySeconds = `qdisc netem 8001: root refcnt 2 limit 1000 delay 1s`
const fxQdiscTextClean = `qdisc noqueue 0: root refcnt 2`

// The JSON half, with the options absent as older iproute2 leaves them.
const fxQdiscJSONBare = `[{"kind":"netem","handle":"8001:","root":true,"options":{"limit":1000}}]`
