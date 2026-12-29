import { computed, ref } from 'vue'
import type { AppSelectOption } from '@/components/AppSelect.vue'

/**
 * An admin list looking back at an earlier challenge year's rows, which Start
 * new year archived. ``pastYear`` is null while it shows this year's;
 * ``pastYears`` are the ones there are, from the list's own answer.
 */
export function usePastYear(reload: () => void) {
  const pastYear = ref<AppSelectOption['value'] | null>(null)
  const pastYears = ref<number[]>([])
  const pastYearOptions = computed<AppSelectOption[]>(() =>
    pastYears.value.map((year) => ({ value: year, label: String(year) }))
  )
  const isPast = computed(() => pastYear.value !== null)
  /** For the list's request. */
  const yearParam = computed(() => (pastYear.value === null ? undefined : Number(pastYear.value)))

  /** For a list of people: an earlier year's, or this year's without those of
   *  one who haven't come back. */
  const peopleYear = computed(() => (isPast.value ? { year: yearParam.value } : { thisYear: true }))

  const togglePast = () => {
    pastYear.value = isPast.value ? null : pastYears.value[0]
    reload()
  }

  return { pastYear, pastYears, pastYearOptions, isPast, yearParam, peopleYear, togglePast }
}
