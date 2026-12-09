package lab

import "time"

func nowRFC3339() string { return time.Now().UTC().Format(time.RFC3339) }

// nowMillis is used for counter-sample intervals, where RFC3339's
// second resolution is too coarse to divide by.
func nowMillis() int64 { return time.Now().UnixMilli() }
