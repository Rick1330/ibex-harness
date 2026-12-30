<script setup lang="ts">
import { computed, ref, watch } from "#imports";
import { activity } from "../data/context";
import { link, title, type Sample } from "../data/console";
const { row } = defineProps<{ row: Sample }>();
const selected = defineModel<Sample>();
const events = activity(row);
const actions = ["Recalled", "Extracted", "Excluded"];
const filter = ref("All");
const turn = ref(0);
const results = computed(() =>
  events.filter(
    (e) =>
      (!turn.value || e.turn === turn.value) &&
      (filter.value === "All" || filter.value === e.action),
  ),
);
watch(
  results,
  (items) => {
    selected.value = items[0]?.memory;
  },
  { immediate: true },
);
</script>
<template>
  <article>
    <h2>Memory activity across turns</h2>
    <div
      class="matrix"
      :style="{
        gridTemplateColumns:
          '84px repeat(' + row.fields.Turns + ',minmax(65px,1fr))',
      }"
    >
      <button :aria-pressed="!turn" @click="turn = 0">All turns</button>
      <button
        v-for="i in Number(row.fields.Turns)"
        :key="i"
        :aria-pressed="turn === i"
        @click="turn = i"
      >
        Turn {{ i }}
      </button>
      <template v-for="action in actions" :key="action"
        ><small>{{ action }}</small>
        <button
          v-for="i in Number(row.fields.Turns)"
          :key="i"
          :aria-label="action + ' turn ' + i"
          @click="
            filter = action;
            turn = i;
          "
        >
          {{
            events.filter((e) => e.action === action && e.turn === i).length ||
            "·"
          }}
        </button></template
      >
    </div>
  </article>
  <article>
    <div class="tools">
      <h2>Memories touched</h2>
      <small>{{ results.length }} linked events</small>
    </div>
    <div class="tools">
      <button
        v-for="a in ['All', ...actions]"
        :key="a"
        :aria-pressed="filter === a"
        @click="
          filter = a;
          if (a === 'All') turn = 0;
        "
      >
        {{ a }}
      </button>
    </div>
    <a
      v-for="e in results"
      :key="e.turn + e.memory.id"
      :href="link('memories', e.memory)"
      class="touch"
      :class="{ chosen: selected === e.memory }"
      @mouseenter="selected = e.memory"
      @focus="selected = e.memory"
    >
      <code>T{{ e.turn }}</code
      ><span
        >{{ title(e.memory)
        }}<small
          >{{ e.memory.fields.Category }} · {{ e.memory.fields.Status }}</small
        ></span
      ><span>{{ e.action }}</span
      ><code>{{ e.score }}</code>
    </a>
    <p v-if="!results.length">
      No linked events for this selection.
      <button
        @click="
          turn = 0;
          filter = 'All';
        "
      >
        Clear filters
      </button>
    </p>
  </article>
</template>
<style scoped>
.matrix,
.touch {
  display: grid;
  align-items: center;
  gap: 6px;
  font-size: 13px;
}
.matrix {
  overflow: auto;
  padding: 12px 0 4px;
}
.touch {
  grid-template-columns: 30px 1fr 75px 37px;
  padding: 11px 8px;
  border-top: var(--rule);
}
.touch small {
  display: block;
}
@media (max-width: 550px) {
  .touch {
    grid-template-columns: 25px 1fr 60px;
    font-size: 12px;
  }
  .touch code:last-child {
    display: none;
  }
}
</style>
