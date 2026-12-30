<script setup lang="ts">
import { searchShortcut } from '../utils/siteInteractions'
import { computed, onMounted, onUnmounted, queryCollection, queryCollectionSearchSections, useContentSearch, useState, useLazyAsyncData, useRoute, watch } from '#imports'
import type { ContentNavigationItem } from '@nuxt/content'

interface SearchLink {
  label: string
  description?: string
  to: string
  icon?: string
}

const props = defineProps<{
  navigation?: ContentNavigationItem[]
}>()

const route = useRoute()


type SearchScope = 'landing' | 'docs' | 'blog' | 'benchmarks' | 'releases'

const scope = computed<SearchScope>(() => {
  if (route.path === '/docs' || route.path.startsWith('/docs/')) return 'docs'
  if (route.path === '/blog' || route.path.startsWith('/blog/')) return 'blog'
  if (route.path === '/benchmarks' || route.path === '/benchmarks/') return 'benchmarks'
  if (route.path === '/releases' || route.path === '/releases/') return 'releases'
  return 'landing'
})

// The built-in shortcut maps Meta to one platform modifier. Accept both
// modifiers and prevent the component from toggling the dialog twice.
const { open } = useContentSearch()
const ready = useState("contentSearchReady", () => false)
function openSearch(event: KeyboardEvent) {
  if (scope.value === 'landing' || !searchShortcut(event)) return
  event.preventDefault()
  event.stopPropagation()
  open.value = true
}
onMounted(() => { window.addEventListener('keydown', openSearch, true); ready.value = true })
onUnmounted(() => { window.removeEventListener('keydown', openSearch, true); ready.value = false })
watch(() => route.path, () => { open.value = false })

const { data: files } = useLazyAsyncData(
  () => `search_sections_${scope.value}`,
  () => {
    if (scope.value === 'docs') return queryCollectionSearchSections('docs')
    if (scope.value === 'blog') return queryCollectionSearchSections('blog')
    return Promise.resolve([])
  },
  { server: false, default: () => [], watch: [scope] },
)

const { data: blogPosts } = useLazyAsyncData(
  'search_blog_navigation',
  async () => {
    if (scope.value !== 'blog') return []
    const posts = await queryCollection('blog').order('date', 'DESC').all()
    return posts.map(post => ({
      title: String(post.title || post.path),
      path: String(post.path),
    })) as ContentNavigationItem[]
  },
  { server: false, default: () => [], watch: [scope] },
)

const benchmarkLinks: SearchLink[] = [
  { label: 'Benchmarks overview', description: 'Published measurements, methodology, and evidence boundaries.', to: '/benchmarks', icon: 'i-lucide-chart-no-axes-column' },
  { label: 'Proxy latency', description: 'Proxy overhead percentiles across runs.', to: '/benchmarks#proxy', icon: 'i-lucide-timer' },
  { label: 'Retrieval quality', description: 'pgvector HNSW recall and search latency by corpus size.', to: '/benchmarks#retrieval', icon: 'i-lucide-database' },
  { label: 'Context ranking', description: 'Ranking and packing evidence for the context assembly path.', to: '/benchmarks#ranking', icon: 'i-lucide-list-ordered' },
  { label: 'Memory writes', description: 'Write-path measurements and gate evidence.', to: '/benchmarks#writes', icon: 'i-lucide-pen-line' },
  { label: 'Extraction', description: 'Worker extraction categories and summary measurements.', to: '/benchmarks#extraction', icon: 'i-lucide-scan-text' },
  { label: 'Methodology', description: 'How each benchmark is run, capped, and reported.', to: '/benchmarks#method', icon: 'i-lucide-flask-conical' },
  { label: 'Raw data', description: 'Source tables and receipts behind the published numbers.', to: '/benchmarks#raw-data', icon: 'i-lucide-table' },
]

const releaseLinks: SearchLink[] = [
  { label: 'All releases', description: 'Every release in the changelog, newest first.', to: '/releases', icon: 'i-lucide-tag' },
  { label: 'Latest release', description: 'The newest user-visible changes, security fixes, and migrations.', to: '/releases', icon: 'i-lucide-sparkles' },
  { label: 'CHANGELOG.md', description: 'The raw changelog in the repository.', to: 'https://github.com/Rick1330/ibex-harness/blob/main/CHANGELOG.md', icon: 'i-lucide-file-text' },
  { label: 'GitHub releases', description: 'Published release artifacts on GitHub.', to: 'https://github.com/Rick1330/ibex-harness/releases', icon: 'i-lucide-github' },
]

const links = computed<SearchLink[] | undefined>(() => {
  if (scope.value === 'benchmarks') return benchmarkLinks
  if (scope.value === 'releases') return releaseLinks
  return undefined
})

const navigation = computed<ContentNavigationItem[] | undefined>(() => {
  if (scope.value === 'docs') return props.navigation
  if (scope.value === 'blog') return blogPosts.value
  return undefined
})
</script>

<template>
  <LazyUContentSearch
    v-if="scope !== 'landing'"
    :files="files"
    :navigation="navigation"
    :links="links"
    :color-mode="false"
  />
</template>
