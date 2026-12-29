<template>
  <!-- What we don't have of someone, after their first password or signing in:
       a student's guardian, then their pronouns. No other page opens until
       they're given (router/index.ts). Laid out as Set your password is. -->
  <main class="pronouns-page">
    <section class="pronouns-card">
      <h1>{{ needsGuardian ? 'Your details' : 'Your pronouns' }}</h1>
      <p v-if="!needsGuardian" class="page-copy">Choose your pronouns to continue.</p>

      <form novalidate @submit.prevent="save">
        <template v-if="needsGuardian">
          <div>
            <h2>Guardian details</h2>
            <p class="page-copy">Add your parent or guardian's details. We'll email them the permission form.</p>
          </div>
          <RegistrationTextField
            id="guardian-first-name"
            v-model="guardian.first_name"
            label="First name"
            autocomplete="off"
            :error="guardianProblems.first_name"
            required
            wide
          />
          <RegistrationTextField
            id="guardian-last-name"
            v-model="guardian.last_name"
            label="Last name"
            autocomplete="off"
            :error="guardianProblems.last_name"
            required
            wide
          />
          <RegistrationTextField
            id="guardian-email"
            v-model="guardian.email"
            label="Email"
            type="email"
            autocomplete="off"
            :error="guardianProblems.email"
            required
            wide
          />
          <h2 v-if="needsPronouns" class="next-section">Your pronouns</h2>
        </template>

        <RegistrationTextField
          v-if="needsPronouns"
          id="pronouns"
          v-model="answer.pronouns"
          label="Pronouns"
          :options="PRONOUN_SELECT_OPTIONS"
          placeholder="Select pronouns"
          :error="problems.pronouns"
          required
          wide
        />
        <RegistrationTextField
          v-if="answer.pronouns === 'Other'"
          id="pronounsOther"
          v-model="answer.pronounsOther"
          label="Your pronouns"
          :max-length="100"
          :error="problems.pronounsOther"
          required
          wide
        />

        <p v-if="saveError" class="error-message" role="alert">{{ saveError }}</p>
        <button type="submit" class="btn btn-primary" :disabled="saving">{{ saving ? 'Saving...' : 'Save' }}</button>
      </form>
      <button type="button" class="text-action" @click="logOut">Log out</button>
    </section>
  </main>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'

import RegistrationTextField from '@/components/registration/RegistrationTextField.vue'
import { isValidRegistrationEmail } from '@/registration/registration'
import { useAuthStore } from '@/stores/auth'
import { apiErrorFromUnknown, logApiError } from '@/utils/apiError'
import { isPlaceholderGuardian } from '@/utils/guardian'
import { landingPath } from '@/utils/landing'
import { takeReturnTo } from '@/utils/postLoginRedirect'
import { PRONOUN_SELECT_OPTIONS, pronounErrors, type PronounAnswer } from '@/utils/pronouns'

const router = useRouter()
const auth = useAuthStore()

const answer = reactive<PronounAnswer>({ pronouns: '', pronounsOther: '' })
const problems = ref<Partial<Record<keyof PronounAnswer, string>>>({})
const saveError = ref('')
const saving = ref(false)

// Which of the two we don't have, as the page opened.
const needsGuardian = auth.user?.needs_guardian === true
const needsPronouns = auth.user?.needs_pronouns === true

// Their parent or guardian: what's on file filled in, but not the student's
// own name standing in for one.
type Guardian = { first_name: string; last_name: string; email: string }
const { first_name, last_name, pg_firstname, pg_lastname, pg_email } = auth.user ?? {}
const nameless = !pg_email?.trim() && isPlaceholderGuardian(pg_firstname, pg_lastname, first_name, last_name)
const guardian = reactive<Guardian>({
  first_name: (!nameless && pg_firstname?.trim()) || '',
  last_name: (!nameless && pg_lastname?.trim()) || '',
  email: pg_email?.trim() || '',
})
const guardianProblems = ref<Partial<Guardian>>({})
function guardianErrors() {
  const errors: Partial<Guardian> = {}
  if (!guardian.first_name.trim()) errors.first_name = "Enter your guardian's first name."
  if (!guardian.last_name.trim()) errors.last_name = "Enter your guardian's last name."
  if (!guardian.email.trim()) errors.email = "Enter your guardian's email."
  else if (!isValidRegistrationEmail(guardian.email)) errors.email = 'Enter a valid email for your guardian.'
  return errors
}

// Saved as their profile saves one. Whether to carry on.
async function saveGuardian() {
  if (!needsGuardian) return true
  try {
    await auth.updateGuardian({
      first_name: guardian.first_name.trim(),
      last_name: guardian.last_name.trim(),
      email: guardian.email.trim().toLowerCase(),
    })
    return true
  } catch (error) {
    const apiError = apiErrorFromUnknown(error, 'Could not save your guardian details. Please try again.')
    logApiError('pronouns-page-guardian', apiError)
    const { first_name, last_name, email } = apiError.fields ?? {}
    guardianProblems.value = { first_name: first_name?.[0], last_name: last_name?.[0], email: email?.[0] }
    if (!first_name && !last_name && !email) saveError.value = apiError.message
    return false
  }
}

async function save() {
  if (saving.value) return
  saveError.value = ''
  problems.value = needsPronouns ? pronounErrors(answer) : {}
  guardianProblems.value = needsGuardian ? guardianErrors() : {}
  if (Object.keys(problems.value).length || Object.keys(guardianProblems.value).length) return

  saving.value = true
  try {
    if (!(await saveGuardian())) return
    if (needsPronouns) await auth.givePronouns(answer)
    // The page they were going to: their profile, after a first password.
    await router.replace(takeReturnTo(router) || landingPath(auth))
  } catch (error) {
    const apiError = apiErrorFromUnknown(error, 'Could not save your pronouns. Please try again.')
    logApiError('give-pronouns', apiError)
    const { pronouns, pronounsOther } = apiError.fields ?? {}
    problems.value = { pronouns: pronouns?.[0], pronounsOther: pronounsOther?.[0] }
    if (!pronouns && !pronounsOther) saveError.value = apiError.message
  } finally {
    saving.value = false
  }
}

async function logOut() {
  await auth.logout()
  await router.replace('/login')
}

onMounted(async () => {
  // Nothing to ask: we have them already.
  if (!needsGuardian && !needsPronouns) await router.replace(landingPath(auth))
})
</script>

<style scoped>
/* The registration form's fields, in the same colours here. */
.pronouns-page {
  --registration-ink: var(--teal);
  --registration-muted: var(--text-muted);
  --registration-green: var(--dark-green);
  --registration-green-dark: #015940;
  --registration-line: var(--border-light);
  --registration-field-line: var(--border-light);
  min-height: calc(100vh - 64px);
  min-height: calc(100dvh - 64px);
  padding: 32px 16px 48px;
  color: var(--teal);
  background: var(--bg-light);
}

.pronouns-card {
  box-sizing: border-box;
  max-width: 560px;
  margin: 0 auto;
  padding: 1.5rem;
  border-radius: 8px;
  background: var(--white);
  box-shadow: 0 2px 4px var(--shadow);
}

h1 {
  margin: 0 0 32px;
  font-size: 1.6rem;
  line-height: 1.2;
}

h2 {
  margin: 0 0 4px;
  font-size: 1.15rem;
  line-height: 1.3;
}

/* A line between their guardian and their pronouns. */
.next-section {
  margin: 8px 0 0;
  padding-top: 24px;
  border-top: 1px solid var(--border-light);
}

.page-copy {
  margin: 0;
  color: var(--text-muted);
  line-height: 1.6;
}

form {
  display: grid;
  gap: 18px;
  margin-top: 22px;
}

.error-message {
  margin: 0;
  padding: 12px 14px;
  border: 1px solid rgba(220, 53, 69, 0.25);
  border-radius: 4px;
  background: rgba(220, 53, 69, 0.06);
  color: var(--danger);
}

.btn {
  justify-content: center;
  width: 100%;
}

.btn:disabled {
  opacity: 0.72;
  cursor: wait;
}

/* Log out: a quiet line under the button. */
.text-action {
  display: block;
  margin: 14px auto 0;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--text-muted);
  font: inherit;
  font-size: 0.9rem;
  cursor: pointer;
}

.text-action:hover,
.text-action:focus-visible {
  color: var(--dark-green);
  text-decoration: underline;
}
</style>
