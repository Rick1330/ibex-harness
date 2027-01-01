import type { PublicOperatorTraceDetail } from "~~/shared/operator/public"
import { formatDuration } from "./format"
import { formatGovernPercent } from "./govern-format"

/**
 * Pure builders for the explore-run Assembly tab. Kept out of the panel so the
 * summed footer row (the former `<tfoot>`) and the independently reported
 * `total_ms` can be asserted without mounting the page.
 */
export type AssemblySummary = NonNullable<PublicOperatorTraceDetail["assembly"]>

export type AssemblyStage = {
  key: string
  label: string
  ms: number
  meaning: string
}

export type AssemblyStageRow = {
  key: string
  label: string
  recorded: string
  share: string
  meaning?: string
  total?: boolean
}

export function assemblyStages(assembly: AssemblySummary | null | undefined): AssemblyStage[] {
  if (!assembly) return []
  return [
    { key: "budget", label: "Budget calculation", ms: assembly.budget_calculation_ms, meaning: "Sizing the context window before anything was retrieved." },
    { key: "directive", label: "Directive load", ms: assembly.directive_load_ms, meaning: "Reading the directive version this run applied." },
    { key: "hot", label: "Hot memory retrieval", ms: assembly.hot_memory_retrieval_ms, meaning: "Retrieval from the always-loaded memory set." },
    { key: "cold", label: "Cold memory retrieval", ms: assembly.cold_memory_retrieval_ms, meaning: "Retrieval that had to leave the cache to answer." },
    { key: "ranking", label: "Ranking", ms: assembly.ranking_ms, meaning: "Ordering the candidates that survived retrieval." },
    { key: "packing", label: "Packing", ms: assembly.packing_ms, meaning: "Choosing which candidates fit the remaining budget." },
    { key: "formatting", label: "Formatting", ms: assembly.formatting_ms, meaning: "Rendering the packed context into the prompt shape." },
  ]
}

/** The stages are recorded independently, so their sum is shown next to the reported total, never instead of it. */
export function assemblyStageShare(ms: number, reportedTotalMs: number | null): string {
  if (!reportedTotalMs) return "—"
  return formatGovernPercent((ms / reportedTotalMs) * 100, 1)
}

/**
 * The stage rows plus the summed footer row the board kept in `<tfoot>`.
 * `IxDataTable` renders a single record list in both shapes, so the footer is
 * the list's final row rather than a second table structure.
 */
export function buildAssemblyStageRows(assembly: AssemblySummary | null | undefined): AssemblyStageRow[] {
  if (!assembly) return []
  const stages = assemblyStages(assembly)
  if (stages.length === 0) return []
  const reportedTotalMs = assembly.total_ms ?? null
  const stageTotal = stages.reduce((sum, stage) => sum + stage.ms, 0)
  return [
    ...stages.map((stage) => ({
      key: stage.key,
      label: stage.label,
      recorded: formatDuration(stage.ms),
      share: assemblyStageShare(stage.ms, reportedTotalMs),
      meaning: stage.meaning,
    })),
    {
      key: "stages-summed",
      label: "Stages summed",
      recorded: formatDuration(stageTotal),
      share: `reported total ${reportedTotalMs === null ? "Not recorded" : formatDuration(reportedTotalMs)}`,
      total: true,
    },
  ]
}
