<template>
  <!-- Show school progress and field warnings. Hard errors appear on the field. -->
  <p v-if="subject === 'school' && state?.status === 'checking'" class="email-check-note email-check-note--checking" role="status">
    Checking this school…
  </p>
  <div v-else-if="state?.status === 'soft' && state.warnings" class="email-check-note__ticks" role="status">
    <label v-for="warning in state.warnings" :key="warning.override" class="email-check-note__tick">
      <input
        type="checkbox"
        :checked="warning.confirmed"
        :aria-invalid="Boolean(state.reviewed) && !warning.confirmed"
        @change="state.confirm?.(warning.override, ($event.target as HTMLInputElement).checked)"
      />
      <span>
        {{ warning.message }}
        <span v-if="state.reviewed && !warning.confirmed" class="email-check-note__needed">
          Tick this box if it's correct, or change the {{ subject }}.
        </span>
      </span>
    </label>
  </div>
  <p v-else-if="state?.status === 'soft'" class="email-check-note email-check-note--warning" role="status">
    {{ state.message }}
  </p>
</template>

<script setup lang="ts">
// Under an email box (or a student's School), once it's left
// (registration/emailFieldCheck): its check under way, or each warning, to
// correct or to tick if it's right (its step's Continue needs it). Without
// ticks (an admin's form, a file's row) it's only shown. A hard problem is the
// box's own error instead.
import type { EmailBoxState } from '@/registration/emailFieldCheck'

withDefaults(
  defineProps<{
    state?: EmailBoxState
    /** What the box holds: an email, or a school. */
    subject?: 'email' | 'school'
  }>(),
  { state: undefined, subject: 'email' },
)
</script>

<style scoped>
/* A line under the box, as its error is: amber for a warning. */
.email-check-note {
  margin: 0.35rem 0 0;
  font-size: 0.82rem;
  line-height: 1.35;
}

.email-check-note--checking {
  color: var(--text-muted);
}

.email-check-note--warning {
  color: #b58500;
}

.email-check-note__ticks {
  display: grid;
  gap: 8px;
  /* Where there's a gap above it already, whoever places it says. */
  margin-top: var(--email-check-gap, 0.5rem);
}

/* As the page's other warnings to tick. */
.email-check-note__tick {
  display: flex;
  align-items: flex-start;
  gap: 0.6rem;
  padding: 0.65rem 0.8rem;
  border: 1px solid #9c7940;
  border-radius: 8px;
  background: #fff8e8;
  color: #543f1e;
  font-size: 0.86rem;
  font-weight: 400;
  line-height: 1.5;
  overflow-wrap: anywhere;
  cursor: pointer;
}

/* Centred on the first line of its text. */
.email-check-note__tick input {
  flex: none;
  width: 1.0625rem;
  height: 1.0625rem;
  margin: calc((1.5em - 1.0625rem) / 2) 0 0;
  font-size: inherit;
  accent-color: var(--dark-green);
  cursor: pointer;
}

.email-check-note__needed {
  display: block;
  color: #982c27;
  font-weight: 600;
}
</style>
