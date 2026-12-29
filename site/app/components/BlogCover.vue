<script setup lang="ts">
import { computed } from "#imports";
const props = defineProps<{
  post: { coverLabel?: string; coverIndex?: number; path: string };
  index: number;
  featured?: boolean;
}>();

const diagrams = [
  ["Request", "Verify caller", "Retrieve", "Denied"],
  ["Candidate", "Compare", "Store", "Duplicate"],
  ["Memories", "Pack to fit", "Context", "Over budget"],
  ["Request", "Proxy", "Reply sent", "Pending"],
];
const nodes = computed(
  () => diagrams[(props.post.coverIndex ?? props.index) - 1] ?? diagrams[0],
);
</script>

<template>
  <div class="blog-cover" aria-hidden="true">
    <span>{{ post.coverLabel || "Request path" }}</span>
    <svg viewBox="0 0 440 188" fill="none">
      <path
        d="M124 65H316m-7-5 7 5-7 5M220 86v55h96m-7-5 7 5-7 5"
        stroke="currentColor"
      />
      <g
        v-for="(label, i) in nodes"
        :key="label"
        :transform="
          'translate(' +
          [68, 220, 372, 372][i] +
          ' ' +
          (i === 3 ? 141 : 65) +
          ')'
        "
      >
        <rect
          x="-57"
          y="-21"
          width="114"
          height="42"
          rx="4"
          :fill="i === 1 ? 'var(--ink)' : 'var(--panel)'"
          :stroke="i === 3 ? 'var(--signal)' : 'var(--line)'"
        />
        <text
          y="5"
          text-anchor="middle"
          :fill="i === 1 ? 'var(--paper)' : 'currentColor'"
        >
          {{ label }}
        </text>
      </g>
      <circle cx="293" cy="141" r="4" fill="var(--signal)" />
    </svg>
  </div>
</template>

<style scoped>
.blog-cover {
  display: grid;
  align-content: center;
  background: radial-gradient(var(--line) 0.8px, transparent 1px) center / 14px
    14px var(--panel);
  border: 1px solid var(--line);
  padding: clamp(12px, 2vw, 32px);
  font: 14px var(--font-mono);
  color: var(--ink);
}
.blog-cover span {
  justify-self: start;
  background: var(--panel);
  color: var(--signal);
  padding: 4px;
}
.blog-cover svg {
  width: 100%;
}
@media (prefers-reduced-motion: reduce) {
  .blog-cover {
    transform: none;
    transition: none;
  }
}
</style>
