<template>
  <!-- After Submit, for someone registering themselves: the code emailed to
       them, before their registration is saved (backend
       apps.users.registration_code). -->
  <section class="confirm-email" aria-labelledby="confirm-email-title">
    <h1 id="confirm-email-title" class="page-title">Confirm your email</h1>
    <p class="confirm-email__sent">
      We've sent a 6-digit code to <strong>{{ asked.email }}</strong>. Enter it to finish registering.
    </p>
    <p class="confirm-email__keep">
      Keep this page open. Your registration isn't saved until you enter the code.
    </p>

    <form novalidate @submit.prevent="confirm">
      <label class="confirm-email__label" for="registration-code">6-digit code</label>
      <input
        id="registration-code"
        ref="inputRef"
        :value="code"
        class="confirm-email__code"
        type="text"
        inputmode="numeric"
        autocomplete="one-time-code"
        maxlength="6"
        :readonly="busy"
        :aria-invalid="Boolean(problem)"
        :aria-describedby="problem ? 'registration-code-error registration-code-hint' : 'registration-code-hint'"
        @input="onInput"
        @paste="onPaste"
      />
      <p v-if="problem" id="registration-code-error" class="confirm-email__error" role="alert">{{ problem }}</p>
      <p id="registration-code-hint" class="confirm-email__hint">
        The code expires in 10 minutes. If you can't find the email, check your spam or junk folder, or use a different
        address. If it still doesn't arrive, contact
        <a :href="`mailto:${SUPPORT_EMAIL}`">BIOTech Support</a>.
      </p>

      <div class="confirm-email__actions">
        <button type="submit" class="btn btn-primary" :disabled="busy">
          {{ busy ? 'Please wait…' : 'Confirm email' }}
        </button>
        <button
          type="button"
          class="btn btn-outline"
          data-test="send-code-again"
          :disabled="busy || secondsLeft > 0"
          @click="$emit('resend')"
        >
          {{ secondsLeft > 0 ? `Send again in ${waitLabel}` : 'Send again' }}
        </button>
        <button
          type="button"
          class="confirm-email__change"
          data-test="change-email"
          :disabled="busy"
          @click="$emit('change')"
        >
          Change email
        </button>
      </div>
      <p v-if="note" class="confirm-email__hint" role="status">{{ note }}</p>
    </form>
  </section>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

import { SUPPORT_EMAIL } from '@/constants/brand'
import type { RegistrationEmailCode } from '@/registration/registrationGateway'

const props = defineProps<{
  /** The address the code went to, and when it can be sent again: a new
   *  object each time it's asked for. */
  asked: RegistrationEmailCode
  busy: boolean
  /** Why the last code, or sending it again, was refused. */
  error: string
}>()

const emit = defineEmits<{ confirm: [code: string]; resend: []; change: [] }>()

const code = ref('')
const inputRef = ref<HTMLInputElement | null>(null)
const missing = ref(false)
const problem = computed(() => (missing.value ? 'Enter the 6-digit code from the email.' : props.error))

const setCode = (text: string) => {
  missing.value = false
  code.value = text.replace(/\D/g, '').slice(0, 6)
  // Only its digits show, whatever was typed.
  if (inputRef.value) inputRef.value.value = code.value
  if (code.value.length === 6) confirm()
}
const onInput = (event: Event) => setCode((event.target as HTMLInputElement).value)
// Pasted with spaces ("123 456"), past the box's six characters.
const onPaste = (event: ClipboardEvent) => {
  const text = event.clipboardData?.getData('text')
  if (!text) return
  event.preventDefault()
  setCode(text)
}

const confirm = () => {
  if (props.busy) return
  if (code.value.length !== 6) {
    missing.value = true
    inputRef.value?.focus()
    return
  }
  emit('confirm', code.value)
}

// Counted down to a time, not by ticks, which a phone's sleeping tab misses.
const secondsLeft = ref(0)
const waitLabel = computed(
  () => `${Math.floor(secondsLeft.value / 60)}:${String(secondsLeft.value % 60).padStart(2, '0')}`,
)
const note = ref('')
let until = 0
const count = () => {
  secondsLeft.value = Math.max(0, Math.ceil((until - Date.now()) / 1000))
}
const start = () => {
  until = Date.now() + props.asked.resendIn * 1000
  count()
}
const timer = setInterval(count, 500)
onBeforeUnmount(() => clearInterval(timer))
start()
watch(
  () => props.asked,
  () => {
    start()
    note.value = props.asked.sent
      ? "We've sent the code again."
      : "You've asked for several codes, so we haven't sent another. Use the latest one you have."
    inputRef.value?.focus()
  },
)
// A refused code is typed again from the start.
watch(
  () => props.error,
  (error) => {
    if (!error) return
    note.value = ''
    inputRef.value?.focus()
    inputRef.value?.select()
  },
)
onMounted(() => inputRef.value?.focus())
</script>

<style scoped>
.confirm-email {
  max-width: 560px;
  margin: 0 auto;
  padding: clamp(24px, 4vw, 36px);
  border: 1px solid rgba(20, 63, 57, 0.13);
  border-radius: 8px;
  background: var(--white);
  color: var(--registration-ink);
}

.confirm-email__sent {
  margin: 14px 0 0;
  line-height: 1.6;
  overflow-wrap: anywhere;
}

.confirm-email__keep {
  margin: 8px 0 26px;
  color: var(--registration-muted);
  font-size: 0.9rem;
  line-height: 1.55;
}

.confirm-email__label {
  display: block;
  margin-bottom: 7px;
  font-size: 0.9rem;
  font-weight: 600;
}

/* Six digits, spaced so they're easy to check against the email. */
.confirm-email__code {
  width: 100%;
  max-width: 260px;
  padding: 0.5rem 0.75rem;
  border: 1px solid var(--registration-field-line);
  border-radius: 6px;
  outline: none;
  background: var(--white);
  color: var(--registration-ink);
  font: inherit;
  font-size: 1.5rem;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  letter-spacing: 0.35em;
}

.confirm-email__code:focus-visible {
  border-color: var(--registration-green);
  box-shadow: 0 0 0 3px rgba(8, 116, 90, 0.14);
}

.confirm-email__code[aria-invalid='true'] {
  border-color: #a93732;
}

.confirm-email__error {
  margin: 8px 0 0;
  color: #982c27;
  font-size: 0.86rem;
  line-height: 1.4;
}

.confirm-email__hint {
  margin: 10px 0 0;
  color: var(--registration-muted);
  font-size: 0.86rem;
  line-height: 1.5;
}

.confirm-email__hint a {
  color: var(--registration-green-dark);
}

.confirm-email__actions {
  margin-top: 26px;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
}

.confirm-email__change {
  min-height: 44px;
  padding: 0 6px;
  border: 0;
  background: transparent;
  color: var(--registration-green-dark);
  font: inherit;
  text-decoration: underline;
  text-underline-offset: 3px;
  cursor: pointer;
}

.confirm-email__change:disabled {
  opacity: 0.6;
  cursor: default;
}
</style>
