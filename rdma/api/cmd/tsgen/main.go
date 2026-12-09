// Command tsgen generates ui-net-test-toy/ui/src/rdma/types.gen.ts from the Go wire structs.
//
//	go run ./cmd/tsgen            # write the file
//	go run ./cmd/tsgen -check     # fail if the file is stale, write nothing
//
// The -check mode is what the pre-commit hook runs: it reports drift
// without touching the working tree.
package main

import (
	"bytes"
	"flag"
	"fmt"
	"os"
	"path/filepath"

	"github.com/jeremykast/rdma-lab/api/internal/tsgen"
)

func main() {
	var (
		src   = flag.String("src", "internal/lab", "directory of Go wire types")
		out   = flag.String("out", "../../ui-net-test-toy/ui/src/rdma/types.gen.ts", "TypeScript file to write")
		check = flag.Bool("check", false, "verify the file is up to date instead of writing it")
	)
	flag.Parse()

	types, err := tsgen.Parse(*src)
	if err != nil {
		fail(err)
	}
	if len(types) == 0 {
		fail(fmt.Errorf("no exported wire types found in %s", *src))
	}
	want := tsgen.Render(types, *src)

	if !*check {
		if err := os.MkdirAll(filepath.Dir(*out), 0o755); err != nil {
			fail(err)
		}
		if err := os.WriteFile(*out, want, 0o644); err != nil {
			fail(err)
		}
		fmt.Printf("wrote %s (%d types)\n", *out, len(types))
		return
	}

	got, err := os.ReadFile(*out)
	if err != nil {
		fail(fmt.Errorf("%s is missing — run 'make rdma-types'", *out))
	}
	if !bytes.Equal(got, want) {
		fmt.Fprintf(os.Stderr,
			"%s is out of date with the Go structs in %s.\nRun 'make rdma-types' and commit the result.\n",
			*out, *src)
		os.Exit(1)
	}
	fmt.Printf("%s is up to date (%d types)\n", *out, len(types))
}

func fail(err error) {
	fmt.Fprintln(os.Stderr, "tsgen:", err)
	os.Exit(1)
}
