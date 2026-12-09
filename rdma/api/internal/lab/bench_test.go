package lab

import "testing"

// parseBench is where a perftest output change turns into wrong numbers
// rather than an error, so these pin the column layout precisely.

// A real ib_send_bw --report_gbits run. The summary is the one row of
// pure numbers; everything above it is a header the parser must skip.
const benchBWOut = `---------------------------------------------------------------------------------------
                    Send BW Test
 Dual-port       : OFF		Device         : rxe_a
 Number of qps   : 1		Transport type : IB
 TX depth        : 128
 Mtu             : 1024[B]
 Link type       : Ethernet
 GID index       : 1
---------------------------------------------------------------------------------------
 local address: LID 0000 QPN 0x0011 PSN 0x5f3c1a
 remote address: LID 0000 QPN 0x0012 PSN 0x8a2b3d
---------------------------------------------------------------------------------------
 #bytes     #iterations    BW peak[Gb/sec]    BW average[Gb/sec]   MsgRate[Mpps]
 65536      160000           3.62               3.58   		   0.006829
---------------------------------------------------------------------------------------
`

func TestParseBenchBandwidth(t *testing.T) {
	var res BenchResult
	parseBench(&res, benchBWOut, false)

	if res.MsgBytes != 65536 {
		t.Errorf("MsgBytes = %d, want 65536", res.MsgBytes)
	}
	if res.Iterations != 160000 {
		t.Errorf("Iterations = %d, want 160000", res.Iterations)
	}
	// Peak and average are distinct columns, and swapping them would
	// misreport the number the UI headlines.
	if res.BWPeakGbps != 3.62 {
		t.Errorf("BWPeakGbps = %v, want 3.62", res.BWPeakGbps)
	}
	if res.BWAvgGbps != 3.58 {
		t.Errorf("BWAvgGbps = %v, want 3.58", res.BWAvgGbps)
	}
	if res.MsgRateMpps != 0.006829 {
		t.Errorf("MsgRateMpps = %v, want 0.006829", res.MsgRateMpps)
	}
	// A bandwidth run must not populate latency fields.
	if res.LatTypicalUs != 0 {
		t.Errorf("bandwidth run set LatTypicalUs = %v", res.LatTypicalUs)
	}
}

// The latency layout shares its first three columns with the bandwidth one
// and diverges after: t_min, t_max, t_typical, t_avg, t_stdev, then the
// percentiles. Reading it with the bandwidth mapping yields plausible
// numbers that mean something else entirely.
const benchLatOut = `---------------------------------------------------------------------------------------
                    Send Latency Test
 Mtu             : 1024[B]
 GID index       : 1
---------------------------------------------------------------------------------------
 #bytes #iterations    t_min[usec]    t_max[usec]  t_typical[usec]    t_avg[usec]    t_stdev[usec]   99% percentile[usec]   99.9% percentile[usec]
 2       1000          16.85          89.42        18.20              19.03          2.11            27.55                  89.42
---------------------------------------------------------------------------------------
`

func TestParseBenchLatency(t *testing.T) {
	var res BenchResult
	parseBench(&res, benchLatOut, true)

	if res.MsgBytes != 2 {
		t.Errorf("MsgBytes = %d, want 2", res.MsgBytes)
	}
	if res.LatMinUs != 16.85 {
		t.Errorf("LatMinUs = %v, want 16.85", res.LatMinUs)
	}
	if res.LatMaxUs != 89.42 {
		t.Errorf("LatMaxUs = %v, want 89.42", res.LatMaxUs)
	}
	// t_typical, not t_avg: the typical figure is the one worth quoting,
	// and they sit in adjacent columns.
	if res.LatTypicalUs != 18.20 {
		t.Errorf("LatTypicalUs = %v, want 18.20 (t_typical, not t_avg 19.03)", res.LatTypicalUs)
	}
	// p99 is the 8th field. t_stdev (2.11) sits immediately before it, so
	// an off-by-one here reports the standard deviation as the tail
	// latency -- a plausible-looking number that is badly wrong.
	if res.LatP99Us != 27.55 {
		t.Errorf("LatP99Us = %v, want 27.55 (not t_stdev 2.11)", res.LatP99Us)
	}
	if res.BWAvgGbps != 0 {
		t.Errorf("latency run set BWAvgGbps = %v", res.BWAvgGbps)
	}
}

func TestParseBenchLatencyWithoutPercentiles(t *testing.T) {
	// Older perftest omits the percentile columns. The row still parses;
	// p99 is simply absent rather than picking up whatever is last.
	out := ` #bytes #iterations    t_min[usec]    t_max[usec]  t_typical[usec]
 2       1000          16.85          89.42        18.20
`
	var res BenchResult
	parseBench(&res, out, true)

	if res.LatTypicalUs != 18.20 {
		t.Errorf("LatTypicalUs = %v, want 18.20", res.LatTypicalUs)
	}
	if res.LatP99Us != 0 {
		t.Errorf("LatP99Us = %v, want 0 when the column is absent", res.LatP99Us)
	}
}

func TestParseBenchTakesTheLastSummaryRow(t *testing.T) {
	// A run with several message sizes prints one row per size. The final
	// row is the one that matters.
	out := ` #bytes     #iterations    BW peak[Gb/sec]    BW average[Gb/sec]   MsgRate[Mpps]
 1024       1000             1.10               1.05               0.128
 65536      160000           3.62               3.58               0.006829
`
	var res BenchResult
	parseBench(&res, out, false)

	if res.MsgBytes != 65536 || res.BWAvgGbps != 3.58 {
		t.Errorf("got %d bytes / %v Gb/s, want the last row (65536 / 3.58)",
			res.MsgBytes, res.BWAvgGbps)
	}
}

func TestParseBenchIgnoresHeaderAndFailureText(t *testing.T) {
	// perftest that could not connect prints no summary row at all. The
	// parser must leave the result empty rather than inventing a number.
	out := ` Unable to read from socket/rdma_cm
 Unable to init the socket connection
`
	var res BenchResult
	parseBench(&res, out, false)

	if res.BWAvgGbps != 0 || res.MsgBytes != 0 {
		t.Errorf("failed run parsed as %d bytes / %v Gb/s, want zero",
			res.MsgBytes, res.BWAvgGbps)
	}
}

func TestBenchModeToolMapping(t *testing.T) {
	// The mode -> binary mapping is what decides whether a "write" run
	// actually exercises one-sided RDMA.
	cases := map[BenchMode]string{
		ModeSend: "ib_send_bw", ModeWrite: "ib_write_bw", ModeRead: "ib_read_bw",
		ModeSendLat: "ib_send_lat", ModeWriteLat: "ib_write_lat", ModeReadLat: "ib_read_lat",
		ModeAtomic: "ib_atomic_bw",
	}
	for mode, want := range cases {
		got, ok := mode.Tool()
		if !ok || got != want {
			t.Errorf("%s.Tool() = %q (%v), want %q", mode, got, ok, want)
		}
	}
	if _, ok := BenchMode("nonsense").Tool(); ok {
		t.Errorf("an unknown mode should not resolve to a tool")
	}
}

func TestBenchModeIsLatency(t *testing.T) {
	for _, m := range []BenchMode{ModeSendLat, ModeWriteLat, ModeReadLat} {
		if !m.IsLatency() {
			t.Errorf("%s should be a latency mode", m)
		}
	}
	for _, m := range []BenchMode{ModeSend, ModeWrite, ModeRead, ModeAtomic} {
		if m.IsLatency() {
			t.Errorf("%s should not be a latency mode", m)
		}
	}
}
