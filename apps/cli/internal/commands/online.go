package commands

import (
	"io"

	"mtx.local/cli/internal/auth"
	"mtx.local/cli/internal/catalog"
	"mtx.local/cli/internal/credentials"
	"mtx.local/cli/internal/output"
	"mtx.local/cli/internal/platform"
	"mtx.local/cli/internal/services"
	"mtx.local/cli/internal/validation"
)

func Online(catalogue catalog.Contract, args []string, in io.Reader, log io.Writer) (output.Result, int) {
	if len(args) < 2 {
		return output.Result{}, 2
	}
	command := args[0] + "." + args[1]
	flags, opts, stdin, ok := parseFlags(command, args[2:])
	if !ok {
		return output.Result{}, 2
	}
	client := platform.Client{Site: flags["site"]}
	store := credentials.Store{Site: client.Site, Profile: flags["profile"]}
	delete(flags, "site")
	delete(flags, "profile")
	if !platform.ValidSite(client.Site) || (stdin && store.Profile != "") || (!stdin && !validation.Identifier(store.Profile)) {
		return output.Result{}, 2
	}
	if command == "auth.login" || command == "auth.resume" {
		if len(flags) > 0 || stdin || opts.NoWait && command == "auth.resume" {
			return output.Result{}, 2
		}
		return auth.Login(client, store, opts, log)
	}
	if opts.NoWait {
		return output.Result{}, 2
	}
	if command == "auth.logout" {
		if len(flags) > 0 {
			return output.Result{}, 2
		}
		token, ok := store.Token(in)
		if !ok {
			return output.Result{}, 3
		}
		return auth.Logout(client, store, token, log)
	}
	request, failure := services.Prepare(catalogue, command, flags)
	if failure != nil {
		return *failure, failure.Code
	}
	token, ok := store.Token(in)
	if !ok {
		return output.Result{}, 3
	}
	return request.Execute(client, store.Profile, token)
}
