package service

import (
	"testing"
	"time"

	"github.com/pquerna/otp/totp"
)

func TestUnit_MatchedTOTPStep(t *testing.T) {
	t.Parallel()
	const secret = "JBSWY3DPEHPK3PXP"
	base := time.Unix(1_700_000_000, 0).UTC()
	current := base.Unix() / totpPeriodSeconds
	codeAt := func(step int64) string {
		t.Helper()
		code, err := totp.GenerateCodeCustom(
			secret, time.Unix(step*totpPeriodSeconds, 0).UTC(), totpValidateOpts,
		)
		if err != nil {
			t.Fatalf("generate code for step %d: %v", step, err)
		}
		return code
	}
	for _, tc := range []struct {
		name string
		step int64
	}{
		{name: "current step", step: current},
		{name: "next step", step: current + 1},
		{name: "previous step", step: current - 1},
	} {
		tc := tc
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			got, ok := matchedTOTPStep(" "+codeAt(tc.step)+" ", secret, base)
			if !ok {
				t.Fatalf("code for step %d not matched", tc.step)
			}
			if got != tc.step {
				t.Fatalf("matched step = %d, want %d", got, tc.step)
			}
		})
	}
	if _, ok := matchedTOTPStep("000000", secret, base); ok {
		t.Fatal("wrong code matched")
	}
	if _, ok := matchedTOTPStep("123456", "not-base32!!!", base); ok {
		t.Fatal("invalid secret matched")
	}
}
