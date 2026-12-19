import { onBeforeUnmount, onMounted, ref } from 'vue'

/** 与 CSS 断点保持一致：760px 以下视为手机 */
export function useIsMobile() {
  const query = window.matchMedia('(max-width: 760px)')
  const isMobile = ref(query.matches)
  const sync = (e: MediaQueryListEvent) => (isMobile.value = e.matches)
  onMounted(() => query.addEventListener('change', sync))
  onBeforeUnmount(() => query.removeEventListener('change', sync))
  return isMobile
}
