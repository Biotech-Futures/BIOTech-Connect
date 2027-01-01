<template>
  <!-- Failed Sending Emails > QuickEmailVerification: the checks on addresses
       that failed, newest first. -->
  <section class="email-check-log" aria-label="Failed email checks" data-test="email-check-log">
    <p v-if="loading" role="status">Loading the failed checks…</p>
    <p v-else-if="error" class="email-check-log__error" role="alert">{{ error }}</p>
    <template v-else-if="checks">
      <p v-if="!checks.configured" data-test="email-checks-no-key">
        No key is set, so emails aren't being checked.
      </p>
      <p v-if="!checks.failures.length && checks.configured">No email checks have failed.</p>
      <table v-if="checks.failures.length">
        <thead>
          <tr>
            <th scope="col">When</th>
            <th scope="col">What went wrong</th>
            <th scope="col">Key</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(failure, index) in checks.failures" :key="index">
            <td>{{ formatStatementTime(failure.at) }}</td>
            <td>{{ failure.reason }}</td>
            <td>{{ failure.key }}</td>
          </tr>
        </tbody>
      </table>
    </template>
  </section>
</template>

<script setup lang="ts">
import { formatStatementTime } from '@/utils/date'
import type { FailedEmailChecks } from '@/utils/systemEmail'

defineProps<{ checks: FailedEmailChecks | null; loading: boolean; error: string }>()
</script>

<style scoped>
.email-check-log {
  padding: 1rem;
  border: 1px solid var(--border-light);
  border-radius: 0.5rem;
  background: var(--white);
  overflow-x: auto;
}

.email-check-log p {
  margin: 0;
  color: var(--text-muted);
}

.email-check-log p + table {
  margin-top: 1rem;
}

.email-check-log .email-check-log__error {
  color: var(--danger);
}

table {
  width: 100%;
  border-collapse: collapse;
}

th,
td {
  padding: 0.6rem 0.75rem;
  border-bottom: 1px solid var(--border-light);
  text-align: left;
}

th {
  color: var(--text-muted);
  font-size: 0.8rem;
  font-weight: 600;
}

tbody tr:last-child td {
  border-bottom: 0;
}

td:first-child {
  white-space: nowrap;
}
</style>
