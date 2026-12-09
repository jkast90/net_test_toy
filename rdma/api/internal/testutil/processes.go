// Package testutil supplies a process-aware Docker fake for lifecycle tests.
package testutil

import (
	"context"
	"regexp"
	"strings"
	"sync"
)

type Runner interface {
	Run(context.Context, string, ...string) ([]byte, error)
}
type Processes struct {
	Base     Runner
	mu       sync.Mutex
	commands map[string][]string
}

func (p *Processes) Run(ctx context.Context, name string, args ...string) ([]byte, error) {
	var out []byte
	var err error
	if p.Base != nil {
		out, err = p.Base.Run(ctx, name, args...)
		if err != nil {
			return out, err
		}
	}
	p.mu.Lock()
	defer p.mu.Unlock()
	if p.commands == nil {
		p.commands = map[string][]string{}
	}
	if name != "docker" || len(args) < 3 || args[0] != "exec" {
		return out, err
	}
	if args[1] == "-d" && len(args) > 3 {
		p.commands[args[2]] = append(p.commands[args[2]], strings.Join(args[3:], " "))
	} else if args[2] == "ps" {
		lines := []string{}
		for _, cmd := range p.commands[args[1]] {
			lines = append(lines, "5 "+cmd)
		}
		return []byte(strings.Join(lines, "\n")), nil
	} else if args[2] == "pkill" {
		pattern := regexp.MustCompile(args[len(args)-1])
		kept := []string{}
		for _, cmd := range p.commands[args[1]] {
			if !pattern.MatchString(cmd) {
				kept = append(kept, cmd)
			}
		}
		p.commands[args[1]] = kept
	}
	return out, err
}
