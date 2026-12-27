<template>
  <!-- After Submit, for someone registering themselves: the code emailed to
       them, before their registration is saved (backend
       apps.users.registration_code). -->
  <div class="confirm-email">
    <button
      type="button"
      class="btn btn-outline back-button"
      data-test="back-to-form"
      :disabled="busy"
      @click="$emit('back')"
    >
      <i class="fas fa-arrow-left" aria-hidden="true"></i> Back
    </button>
    <section class="confirm-email__card" aria-labelledby="confirm-email-title">
      <h1 id="confirm-email-title" class="page-title">Confirm your email</h1>
      <p class="confirm-email__sent">
        We've sent a 6-digit code to <strong>{{ asked.email }}</strong>. Enter it to finish registering.
      </p>
      <p class="confirm-email__keep">
        Keep this page open. Your registration isn't saved until you enter the code.
      </p>

      <form novalidate @submit.prevent="confirm">
        <RegistrationTextField
          id="registration-code"
          ref="fieldRef"
          class="confirm-email__code"
          :model-value="code"
          label="6-digit code"
          inputmode="numeric"
          autocomplete="one-time-code"
          :max-length="6"
          :readonly="busy"
          hint="The code expires in 10 minutes."
          :error="problem"
          @update:model-value="setCode"
          @paste="onPaste"
        >
          <template v-if="canPaste" #beside>
            <button
              type="button"
              class="btn btn-outline"
              data-test="paste-code"
              :disabled="busy"
              @click="pasteCode"
            >
              <i class="fas fa-paste" aria-hidden="true"></i> Paste
            </button>
          </template>
          <!-- Read out as it appears: they're in the box already. -->
          <template #error><span role="alert">{{ problem }}</span></template>
        </RegistrationTextField>
        <p class="confirm-email__help">
          If you can't find the email, check your spam or junk folder, or go back and use a different address. If it
          still doesn't arrive, contact <a :href="`mailto:${SUPPORT_EMAIL}`">BIOTech Support</a>.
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
        </div>
        <p v-if="note" class="confirm-email__help" role="status">{{ note }}</p>
      </form>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

import RegistrationTextField from '@/components/registration/RegistrationTextField.vue'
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

const emit = defineEmits<{ confirm: [code: string]; resend: []; back: [] }>()

const code = ref('')
const fieldRef = ref<InstanceType<typeof RegistrationTextField> | null>(null)
const box = () => (fieldRef.value?.$el as HTMLElement | undefined)?.querySelector('input')
// What's wrong with what's typed or pasted, before it's sent.
const entryProblem = ref('')
const problem = computed(() => entryProblem.value || props.error)

const setCode = (text: string) => {
  entryProblem.value = ''
  code.value = text.replace(/\D/g, '').slice(0, 6)
  // Only its digits show, whatever was typed.
  const input = box()
  if (input) input.value = code.value
  if (code.value.length === 6) confirm()
}
// Pasted with spaces ("123 456"), past the box's six characters.
const onPaste = (event: ClipboardEvent) => {
  const text = event.clipboardData?.getData('text')
  if (!text) return
  event.preventDefault()
  setCode(text)
}

// The Paste button: what they copied from the email, if it's a code. Only
// where the browser lets a page read it.
const canPaste = typeof navigator.clipboard?.readText === 'function'
const pasteCode = async () => {
  let text: string
  try {
    text = await navigator.clipboard.readText()
  } catch {
    entryProblem.value = "Your browser didn't allow pasting with this button. Paste or type the code in the box."
    box()?.focus()
    return
  }
  if (text.replace(/\D/g, '').length === 6) {
    setCode(text)
    return
  }
  entryProblem.value = "You haven't copied a 6-digit code. Copy it from the email, then paste it here."
  box()?.focus()
}

const confirm = () => {
  if (props.busy) return
  if (code.value.length !== 6) {
    entryProblem.value = 'Enter the 6-digit code from the email.'
    box()?.focus()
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
    box()?.focus()
  },
)
// A refused code is typed again from the start.
watch(
  () => props.error,
  (error) => {
    if (!error) return
    note.value = ''
    box()?.focus()
    box()?.select()
  },
)
onMounted(() => box()?.focus())
</script>

<style scoped>
.confirm-email {
  max-width: 560px;
  margin: 0 auto;
}

.confirm-email__card {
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

/* The form's own box, but only as wide as six digits need, and spaced so
   they're easy to check against the email. */
.confirm-email__code :deep(.app-input) {
  max-width: 160px;
  font-variant-numeric: tabular-nums;
  letter-spacing: 0.2em;
}

/* As the hint under the box. */
.confirm-email__help {
  margin: 10px 0 0;
  color: var(--registration-muted);
  font-size: 0.8rem;
  line-height: 1.4;
}

.confirm-email__help a {
  color: var(--registration-green-dark);
}

.confirm-email__actions {
  margin-top: 26px;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
}
</style>
