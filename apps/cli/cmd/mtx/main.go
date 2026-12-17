package main

import (
	"os"

	"mtx.local/cli/internal/app"
)

func main() { os.Exit(app.Run(os.Args[1:], os.Stdin, os.Stdout, os.Stderr)) }
