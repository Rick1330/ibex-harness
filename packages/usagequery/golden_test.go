package usagequery

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/google/uuid"
)

// Hardcoded relative path — never construct from a variable (Codacy path traversal).
const goldenOrgTimePath = "testdata/org_time_aggregate.sql"

func TestGoldenSQL_OrgTimeAggregate(t *testing.T) {
	t.Parallel()
	r := mustRender(t, Query{
		Shape: ShapeOrgTimeAggregate,
		OrgID: uuid.MustParse("11111111-1111-1111-1111-111111111111"),
		Start: time.Date(2026, 1, 1, 0, 0, 0, 0, time.UTC),
		End:   time.Date(2026, 1, 2, 0, 0, 0, 0, time.UTC),
		Limit: 100,
	})
	assertGoldenEqual(t, r.SQL)
}

func TestRenderCompletenessAllRows(t *testing.T) {
	t.Parallel()
	org := uuid.MustParse("11111111-1111-1111-1111-111111111111")
	agent := uuid.MustParse("22222222-2222-2222-2222-222222222222")
	start := time.Date(2026, 1, 1, 0, 0, 0, 0, time.UTC)
	end := start.Add(24 * time.Hour)
	cases := []struct {
		name string
		q    Query
	}{
		{
			name: "agent_session",
			q: Query{
				Shape: ShapeAgentSessionBreakdown, OrgID: org, AgentID: &agent,
				Start: start, End: end, Limit: 50,
			},
		},
		{
			name: "fallback",
			q: Query{
				Shape: ShapeFallbackAttribution, OrgID: org,
				Start: start, End: end, Limit: 50,
			},
		},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			assertCompletenessAllRowsExpr(t, mustRender(t, tc.q).SQL)
		})
	}
}

func TestAllShapesUseEffectiveUsageView(t *testing.T) {
	t.Parallel()
	org := uuid.MustParse("11111111-1111-1111-1111-111111111111")
	agent := uuid.MustParse("22222222-2222-2222-2222-222222222222")
	start := time.Date(2026, 1, 1, 0, 0, 0, 0, time.UTC)
	end := start.Add(24 * time.Hour)
	cases := []struct {
		name string
		q    Query
	}{
		{
			name: "org_time_aggregate",
			q: Query{
				Shape: ShapeOrgTimeAggregate, OrgID: org, Start: start, End: end, Limit: 100,
			},
		},
		{
			name: "agent_session_breakdown",
			q: Query{
				Shape: ShapeAgentSessionBreakdown, OrgID: org, AgentID: &agent,
				Start: start, End: end, Limit: 50,
			},
		},
		{
			name: "request_point_lookup",
			q: Query{
				Shape: ShapeRequestPointLookup, OrgID: org, RequestID: "req-1",
				Start: start, End: end, Limit: 1,
			},
		},
		{
			name: "fallback_attribution",
			q: Query{
				Shape: ShapeFallbackAttribution, OrgID: org, Start: start, End: end, Limit: 50,
			},
		},
		{
			name: "tool_correlation",
			q: Query{
				Shape: ShapeToolCorrelation, OrgID: org, Start: start, End: end, Limit: 50,
			},
		},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			sql := mustRender(t, tc.q).SQL
			if !strings.Contains(sql, "ibex.usage_facts_effective") {
				t.Fatalf("%s does not query ibex.usage_facts_effective:\n%s", tc.name, sql)
			}
			legacySQL := strings.ReplaceAll(sql, "ibex.usage_facts_effective", "")
			if strings.Contains(legacySQL, "ibex.usage_facts") {
				t.Fatalf("%s still queries legacy ibex.usage_facts:\n%s", tc.name, sql)
			}
		})
	}
}

func TestGoldenSQL_OrgTimeHasOrgPredicate(t *testing.T) {
	t.Parallel()
	b, err := os.ReadFile(goldenOrgTimePath)
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(string(b), "org_id") {
		t.Fatalf("%s missing org_id", filepath.Base(goldenOrgTimePath))
	}
}

func mustRender(t *testing.T, q Query) Rendered {
	t.Helper()
	r, err := RenderSQL(q, BudgetLimits{MaxRows: 10000})
	if err != nil {
		t.Fatal(err)
	}
	return r
}

func assertCompletenessAllRowsExpr(t *testing.T, sql string) {
	t.Helper()
	want := "if(countIf(completeness != 'complete') = 0, 'complete', 'partial')"
	if !strings.Contains(sql, want) {
		t.Fatalf("missing all-rows completeness expression\ngot:\n%s", sql)
	}
	if strings.Contains(sql, "any(completeness)") {
		t.Fatalf("legacy any(completeness) must not appear:\n%s", sql)
	}
}

func assertGoldenEqual(t *testing.T, sql string) {
	t.Helper()
	want, err := os.ReadFile(goldenOrgTimePath)
	if err != nil {
		t.Fatalf("read golden: %v", err)
	}
	if !strings.Contains(sql, "org_id = ?") {
		t.Fatalf("rendered SQL missing org_id predicate:\n%s", sql)
	}
	if normalizeWS(sql) != normalizeWS(string(want)) {
		t.Fatalf("golden mismatch\ngot:\n%s\nwant:\n%s", sql, want)
	}
}

func normalizeWS(s string) string {
	return strings.Join(strings.Fields(s), " ")
}
