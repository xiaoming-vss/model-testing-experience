package commands

import (
	"slices"
	"strings"

	"mtx.local/cli/internal/auth"
)

func parseFlags(command string, args []string) (map[string]string, auth.Options, bool, bool) {
	flags := map[string]string{}
	opts := auth.Options{Resume: command == "auth.resume"}
	stdin := false
	switches := map[string]*bool{"pat-stdin": &stdin, "no-wait": &opts.NoWait}
	if command == "auth.login" {
		switches["review"] = &opts.Review
		switches["external"] = &opts.External
		switches["platform-ai"] = &opts.Platform
		switches["generation"] = &opts.Generation
	}
	for i := 0; i < len(args); i++ {
		key, ok := strings.CutPrefix(args[i], "--")
		if !ok {
			return nil, opts, false, false
		}
		if flag := switches[key]; flag != nil {
			if *flag {
				return nil, opts, false, false
			}
			*flag = true
			continue
		}
		if command == "auth.login" && (key == "create-sprint" || key == "create-requirement") {
			op := strings.TrimPrefix(key, "create-") + ":create"
			if slices.Contains(opts.Creation, op) {
				return nil, opts, false, false
			}
			opts.Creation = append(opts.Creation, op)
			continue
		}
		if i+1 >= len(args) || flags[key] != "" || args[i+1] == "" {
			return nil, opts, false, false
		}
		i++
		flags[key] = args[i]
	}

	return flags, opts, stdin, true
}
