package main

import (
	"fmt"
	"os"

	"mtx.local/cli/internal/installer"
)

// The publisher pins this verification key at build time.
var publicKey string

func main() {
	if err := installer.Run(publicKey); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
