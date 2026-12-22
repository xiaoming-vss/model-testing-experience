package app

import (
	"encoding/json"
	"fmt"
	"io"
	"strings"

	"mtx.local/cli/internal/catalog"
	"mtx.local/cli/internal/commands"
	"mtx.local/cli/internal/output"
	"mtx.local/cli/internal/skills"
)

const version = "0.9.0"

func Run(args []string, in io.Reader, out, diagnostic io.Writer) int {
	c, err := catalog.Load()
	if err != nil {
		fmt.Fprintln(diagnostic, "invalid embedded contract")
		return 8
	}
	write := func(value any) int { return output.Write(out, diagnostic, value) }
	fail := func(code int, message string) int {
		if status := write(map[string]any{"code": code, "message": message, "data": nil}); status != 0 {
			return status
		}
		return code
	}
	if len(args) == 0 || len(args) == 1 && (args[0] == "--help" || args[0] == "-h" || args[0] == "help") {
		_, err := fmt.Fprintf(out, "MTX CLI %s  (offline schema + scoped platform commands)\n\nUsage:\n  mtx version\n  mtx schema [command | --all]\n  mtx <group> <command> --help  (offline JSON schema)\n  mtx skill list\n  mtx skill install|verify --agent codex|claude-code|zcode [--name mtx-workflow|mtx-candidate-review|mtx-case-lookup]\n  mtx doctor --site URL --profile NAME\n  mtx auth login --site URL --profile NAME [--no-wait] [--generation] [--platform-ai] [--external] [--review] [--create-sprint] [--create-requirement]\n  mtx sprint preview|create --project P --request-id UUID --file sprint.json [--preview TOKEN] --site URL --profile NAME\n  mtx requirement preview|create --sprint S --request-id UUID --file requirement.json [--preview TOKEN] --site URL --profile NAME\n  mtx auth resume|whoami|logout --site URL --profile NAME\n  mtx generation plan --requirement R --goal requirement_analysis|case_names|detailed_cases [--regenerate true] --site URL --profile NAME\n  mtx generation graph --requirement ID --site URL --profile NAME\n  mtx generation run --requirement R --kind function --stage case_names --connection ID --request-id UUID --site URL --profile NAME\n  mtx generation wait --attempt ID [--timeout 60] --site URL --profile NAME\n  mtx external prepare --requirement R --stage case_names --site URL --profile NAME\n  mtx external submit --requirement R --stage case_names --attempt ID --file points.json --site URL --profile NAME\n  mtx external|review validate  (submit flags, local only)\n  mtx external|review resume  (prepare flags, local only)\n  mtx generation resume  (status flags, local only)\n  mtx case list --project ID --site URL --pat-stdin\n\nCommands (replace dot with space):\n  %s\n", version, strings.Join(c.Names(), "\n  "))
		if err != nil {
			return 5
		}
		return 0
	}
	if len(args) == 1 && (args[0] == "version" || args[0] == "--version") {
		return write(map[string]any{"name": "mtx", "version": version, "contractVersion": c.Version, "offline": false})
	}
	if len(args) == 3 && (args[2] == "--help" || args[2] == "-h") {
		args = []string{"schema", args[0] + "." + args[1]}
	}
	if args[0] == "schema" {
		if len(args) == 1 {
			return write(c.Names())
		}
		if len(args) == 2 {
			if args[1] == "--all" {
				return write(c)
			}
			if target := catalog.LocalParameters(args[1]); target != "" {
				var op struct{ Parameters, Request json.RawMessage }
				if json.Unmarshal(c.Commands[target], &op) != nil {
					return fail(8, "invalid contract")
				}
				return write(map[string]any{"local": true, "method": "LOCAL", "parametersFrom": target, "command": args[1], "parameters": op.Parameters, "request": op.Request, "authentication": "same site and credential; no HTTP request"})
			}
			if cmd, ok := c.Commands[args[1]]; ok {
				return write(cmd)
			}
		}
		return fail(2, "expected mtx schema [command | --all]")
	}
	if args[0] == "skill" {
		if len(args) == 2 && args[1] == "list" {
			items, e := skills.Inventory()
			if e != nil {
				return fail(8, "invalid embedded skill")
			}
			return write(output.Result{Code: 0, Message: "ok", Data: map[string]any{"items": items, "total": len(items), "default": skills.Name, "version": version}})
		}
		name := skills.Name
		if len(args) == 6 && args[4] == "--name" {
			name = args[5]
			args = args[:4]
		}
		if len(args) != 4 || (args[1] != "install" && args[1] != "verify") || args[2] != "--agent" || (args[3] != "codex" && args[3] != "claude-code" && args[3] != "zcode") {
			return fail(2, "use mtx skill install|verify --agent codex|claude-code|zcode [--name mtx-workflow|mtx-candidate-review|mtx-case-lookup]")
		}
		if args[1] == "verify" {
			digest, e := skills.Verify(args[3], name)
			if e != nil {
				return fail(5, "skill missing or different from this CLI; inspect your local edits")
			}
			return write(output.Result{Code: 0, Message: "ok", Data: map[string]string{"version": version, "name": name, "sha256": digest}})
		}
		path, e := skills.Install(args[3], name)
		if e != nil {
			return fail(5, "cannot install skill; check path and existing edits")
		}
		return write(output.Result{Code: 0, Message: "ok", Data: map[string]string{"path": path, "name": name}})
	}
	if args[0] == "doctor" {
		identity, status := commands.Online(c, append([]string{"auth", "whoami"}, args[1:]...), in, diagnostic)
		if status != 0 {
			return fail(status, "cannot verify site and identity; check credential and site")
		}
		return write(output.Result{Code: 0, Message: "ok", Data: map[string]any{"version": version, "contract": c.Version, "identity": identity.Data, "commands": len(c.Commands)}})
	}
	reply, status := commands.Online(c, args, in, diagnostic)
	if status == 2 && reply.Message == "" && len(args) >= 2 {
		name := args[0] + "." + args[1]
		if _, ok := c.Commands[name]; ok {
			return fail(2, "check mtx schema "+name+" and supply --site with --profile or --pat-stdin")
		}
	}
	if reply.Message == "" {
		return fail(status, map[int]string{2: "check command, --site and --profile or --pat-stdin", 3: "credential or keyring unavailable", 6: "request failed", 8: "incompatible response"}[status])
	}
	if err := write(reply); err != 0 {
		return err
	}
	return status
}
