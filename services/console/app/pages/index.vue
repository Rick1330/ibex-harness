<script setup lang="ts">
import OverviewView from "@/components/console/overview/OverviewView.vue"

/**
 * Overview (board 11).
 *
 * The page has no query state: every filter the design puts on this surface is a
 * time range in the top bar, and the panels read one snapshot each. `?demo=0`
 * still reaches the view, which is where demo resolution lives.
 */
useHead({ title: "Overview · IBEX Console" })
</script>

<template>
  <OverviewView />
</template>
