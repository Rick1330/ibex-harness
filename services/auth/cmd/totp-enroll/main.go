// Command totp-enroll is the internal operator CLI for AuthService TOTP
// enrollment. It is a thin entrypoint; the implementation lives in
// internal/totpenroll so it can be unit tested without a live Auth service.
package main

import (
	"os"

	"github.com/Rick1330/ibex-harness/services/auth/internal/totpenroll"
)

func main() {
	os.Exit(totpenroll.Run(os.Args[1:], os.Stdin, os.Stdout, os.Stderr))
}
