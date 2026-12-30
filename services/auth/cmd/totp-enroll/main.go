// Command totp-enroll is the internal operator CLI for AuthService TOTP
// enrollment. It is a thin entrypoint; the implementation lives in
// internal/totpenroll so it can be unit tested without a live Auth service.
package main

import (
	"io"
	"os"

	"github.com/Rick1330/ibex-harness/services/auth/internal/totpenroll"
)

func main() {
	os.Exit(run(os.Args[1:], os.Stdin, os.Stdout, os.Stderr))
}

func run(args []string, stdin io.Reader, stdout, stderr io.Writer) int {
	return totpenroll.Run(args, stdin, stdout, stderr)
}
