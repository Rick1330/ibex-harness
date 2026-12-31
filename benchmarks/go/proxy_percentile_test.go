package gobench

import (
	"testing"
	"time"
)

func TestUnit_NearestRankDuration_FixedValues(t *testing.T) {
	sorted := make([]time.Duration, 100)
	for i := range sorted {
		sorted[i] = time.Duration(i+1) * time.Millisecond
	}
	cases := []struct {
		p    float64
		want time.Duration
	}{
		{0.50, 50 * time.Millisecond},
		{0.95, 95 * time.Millisecond},
		{0.99, 99 * time.Millisecond},
		{0.0, 1 * time.Millisecond},
		{1.0, 100 * time.Millisecond},
	}
	for _, tc := range cases {
		if got := nearestRankDuration(sorted, tc.p); got != tc.want {
			t.Fatalf("p=%.2f: got %v, want %v", tc.p, got, tc.want)
		}
	}
}

func TestUnit_NearestRankDuration_SmallSets(t *testing.T) {
	ten := []time.Duration{
		1 * time.Millisecond, 2 * time.Millisecond, 3 * time.Millisecond, 4 * time.Millisecond,
		5 * time.Millisecond, 6 * time.Millisecond, 7 * time.Millisecond, 8 * time.Millisecond,
		9 * time.Millisecond, 10 * time.Millisecond,
	}
	if got := nearestRankDuration(ten, 0.50); got != 5*time.Millisecond {
		t.Fatalf("p50: got %v, want 5ms", got)
	}
	if got := nearestRankDuration(ten, 0.95); got != 10*time.Millisecond {
		t.Fatalf("p95: got %v, want 10ms", got)
	}
	if got := nearestRankDuration(ten, 0.99); got != 10*time.Millisecond {
		t.Fatalf("p99: got %v, want 10ms", got)
	}
	single := []time.Duration{7 * time.Millisecond}
	for _, p := range []float64{0.0, 0.50, 0.95, 0.99, 1.0} {
		if got := nearestRankDuration(single, p); got != 7*time.Millisecond {
			t.Fatalf("single p=%.2f: got %v, want 7ms", p, got)
		}
	}
}

func TestUnit_NearestRankDuration_Empty(t *testing.T) {
	for _, p := range []float64{0.0, 0.50, 0.95, 0.99, 1.0} {
		if got := nearestRankDuration(nil, p); got != 0 {
			t.Fatalf("empty p=%.2f: got %v, want 0", p, got)
		}
	}
	if got := nearestRankDuration([]time.Duration{}, 0.50); got != 0 {
		t.Fatalf("empty literal: got %v, want 0", got)
	}
}
