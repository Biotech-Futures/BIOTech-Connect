<template>
  <div class="student-editor">
    <div v-if="showIdentity" class="student-editor__grid">
      <RegistrationTextField
        :id="fieldId('firstName')"
        v-model="student.firstName"
        label="First name"
        autocomplete="given-name"
        :error="fieldError('firstName')"
        :required="markRequired"
      />
      <RegistrationTextField
        :id="fieldId('lastName')"
        v-model="student.lastName"
        label="Last name"
        autocomplete="family-name"
        :error="fieldError('lastName')"
        :required="markRequired"
      />
      <RegistrationTextField
        :id="fieldId('email')"
        v-model="student.email"
        label="Student email"
        type="email"
        autocomplete="email"
        :error="fieldError('email')"
        :required="markRequired"
        wide
        @blur="emit('box-left', 'email')"
      >
        <template #error>
          <EmailBoxError
            :error="fieldError('email')"
            :state="ownEmail ? emailState?.(`${prefix}.email`, student.email) : undefined"
          />
        </template>
      </RegistrationTextField>
      <!-- Checked as it's left: a warning to tick, under it. -->
      <EmailCheckNote
        class="student-editor__note"
        :state="emailState?.(`${prefix}.email`, student.email)"
      />
    </div>

    <template v-if="showProfile">
      <div class="student-editor__grid">
        <!-- Checked as it's left too: a university gets a warning to tick. -->
        <div class="student-editor__cell">
          <RegistrationTextField
            :id="fieldId('school')"
            v-model="student.school"
            label="School"
            autocomplete="organization"
            :suggestions="schoolSuggestions"
            :error="fieldError('school')"
            :required="markRequired"
            @blur="emit('box-left', 'school')"
          />
          <EmailCheckNote
            subject="school"
            :state="emailState?.(`${prefix}.school`, student.school)"
          />
        </div>
        <label class="select-field">
          <span>Year level <span v-if="markRequired" class="required-mark" aria-hidden="true">*</span></span>
          <AppSelect
            :id="fieldId('yearLevel')"
            class="app-input"
            :model-value="student.yearLevel"
            :options="YEAR_LEVEL_OPTIONS"
            placeholder="Select a year"
            :aria-invalid="Boolean(fieldError('yearLevel'))"
            :aria-describedby="
              fieldError('yearLevel') ? `${fieldId('yearLevel')}-error` : undefined
            "
            :required="markRequired"
            @update:model-value="
              (value) => (student.yearLevel = String(value ?? '') as StudentDetails['yearLevel'])
            "
          />
          <span
            v-if="fieldError('yearLevel')"
            :id="`${fieldId('yearLevel')}-error`"
            class="student-editor__error"
          >
            {{ fieldError('yearLevel') }}
          </span>
        </label>
        <RegistrationTextField
          :id="fieldId('country')"
          v-model="student.country"
          label="Country"
          autocomplete="country-name"
          :options="countryOptions.length ? countryOptions : undefined"
          :placeholder="countryOptions.length ? 'Select a country' : undefined"
          :error="fieldError('country')"
          :required="markRequired"
        />
        <RegistrationTextField
          :id="fieldId('state')"
          v-model="student.state"
          :label="stateLabel()"
          autocomplete="address-level1"
          :options="stateOptions.length ? stateOptions : undefined"
          :suggestions="regionSuggestions"
          :placeholder="stateOptions.length ? 'Select a state' : undefined"
          :error="fieldError('state')"
          :required="markRequired && isAustralia(student.country)"
          :optional="!isAustralia(student.country)"
        />
        <!-- For who registers them to give, if they know: left blank, the
             student is asked when they set their password. -->
        <template v-if="askPronouns">
          <RegistrationTextField
            :id="fieldId('pronouns')"
            v-model="student.pronouns"
            label="Pronouns"
            :options="THEIR_PRONOUN_SELECT_OPTIONS"
            placeholder="Select pronouns"
            :error="fieldError('pronouns')"
            optional
            clearable
          />
          <RegistrationTextField
            v-if="student.pronouns === 'Other'"
            :id="fieldId('pronounsOther')"
            v-model="student.pronounsOther"
            label="Their pronouns"
            :max-length="100"
            :error="fieldError('pronounsOther')"
            required
          />
        </template>
      </div>

      <RegistrationInterestSelector
        v-if="showInterests"
        :id="fieldId('interests')"
        v-model="student.interests"
        label="Area(s) of Interest"
        :show-required="false"
        :error="fieldError('interests')"
      />

      <!-- Theirs to give: not asked for a student someone else registers. -->
      <RegistrationProfileExtras
        v-if="registrant"
        v-model:pronouns="student.pronouns"
        v-model:pronouns-other="student.pronounsOther"
        :prefix="prefix"
        :errors="errors"
        :preview-url="previewUrl"
        @photo-selected="emit('photo-selected', $event)"
        @remove-photo="emit('remove-photo')"
      />
    </template>

    <div
      v-if="showGuardian"
      class="guardian-editor"
      :role="allowGuardianDefer ? 'group' : undefined"
      :aria-labelledby="allowGuardianDefer ? fieldId('guardian-question') : undefined"
      :aria-describedby="allowGuardianDefer ? fieldId('guardian-context') : undefined"
    >
      <div v-if="allowGuardianDefer" class="guardian-intro">
        <strong :id="fieldId('guardian-question')">
          Do you know this {{ section === 'teammate' ? 'team member' : 'student' }}’s guardian contact details? (Optional)
        </strong>
        <small :id="fieldId('guardian-context')">
          If not provided now, the student will need to add these details before guardian
          permission can be requested.
        </small>
      </div>

      <div v-if="allowGuardianDefer || !student.guardianDeferred" class="student-editor__grid">
        <RegistrationTextField
          :id="fieldId('guardian.firstName')"
          v-model="student.guardian.firstName"
          label="Guardian first name"
          :error="fieldError('guardian.firstName')"
          :required="guardianRequired"
        />
        <RegistrationTextField
          :id="fieldId('guardian.lastName')"
          v-model="student.guardian.lastName"
          label="Guardian last name"
          :error="fieldError('guardian.lastName')"
          :required="guardianRequired"
        />
        <RegistrationTextField
          :id="fieldId('guardian.email')"
          v-model="student.guardian.email"
          label="Guardian email"
          type="email"
          :error="fieldError('guardian.email')"
          :required="guardianRequired"
          wide
          @blur="emit('box-left', 'guardian.email')"
        />
        <EmailCheckNote
          class="student-editor__note"
          :state="emailState?.(`${prefix}.guardian.email`, student.guardian.email)"
        />
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, watch, watchEffect } from 'vue'

import AppSelect, { type AppSelectOption } from '@/components/AppSelect.vue'
import EmailBoxError from '@/components/registration/EmailBoxError.vue'
import EmailCheckNote from '@/components/registration/EmailCheckNote.vue'
import RegistrationInterestSelector from '@/components/registration/RegistrationInterestSelector.vue'
import RegistrationProfileExtras from '@/components/registration/RegistrationProfileExtras.vue'
import RegistrationTextField from '@/components/registration/RegistrationTextField.vue'
import {
  isAustralia,
  stateLabel,
  type StudentDetails,
} from '@/registration/registration'
import type { EmailBoxState, StudentBoxField } from '@/registration/emailFieldCheck'
import { useCountryOptions, useStateOptions } from '@/registration/useLocationOptions'
import { THEIR_PRONOUN_SELECT_OPTIONS } from '@/utils/pronouns'

const props = withDefaults(
  defineProps<{
    prefix: string
    section: 'identity' | 'profile' | 'guardian' | 'full' | 'teammate'
    errors: Record<string, string>
    allowGuardianDefer?: boolean
    requiredTeammate?: boolean
    showInterests?: boolean
    /** Schools the others in their group gave, offered as theirs is typed. */
    schoolSuggestions?: string[]
    /** States the others in their group gave, for countries without a list. */
    regionSuggestions?: string[]
    /** Its boxes' checks, by their paths (registration/emailFieldCheck): the
     *  state for the address (or school) there now. */
    emailState?: (path: string, email: string) => EmailBoxState | undefined
    /** The student is the one registering, so an account they already have is
     *  theirs to sign in to instead; not so for one registered by someone else. */
    ownEmail?: boolean
    /** Their profile step asks for their pronouns and photo too. */
    registrant?: boolean
    /** Asks who registers them for their pronouns, under their country and state. */
    askPronouns?: boolean
    previewUrl?: string
  }>(),
  {
    allowGuardianDefer: false,
    showInterests: true,
    schoolSuggestions: () => [],
    regionSuggestions: () => [],
    emailState: undefined,
    ownEmail: false,
    registrant: false,
    askPronouns: false,
    previewUrl: '',
  },
)

const emit = defineEmits<{
  // Its student's or guardian's email box, or the School, left: the page
  // checks it (registration/emailFieldCheck).
  'box-left': [field: StudentBoxField]
  'photo-selected': [file: File]
  'remove-photo': []
}>()
const student = defineModel<StudentDetails>('student', { required: true })

const YEAR_LEVEL_OPTIONS: AppSelectOption[] = ['9', '10', '11', '12'].map((year) => ({
  value: year,
  label: `Year ${year}`,
}))
// Countries and their states from the database for dropdowns.
const countryOptions = useCountryOptions()
const stateOptions = useStateOptions(() => student.value.country)
// Another country: its state or region starts again (NSW isn't Algeria's).
// Only for the same student, and only from a country they'd picked: the
// first one picked (none to start) keeps what's there. The form can be
// handed another (a list's student removed), whose own state stays.
watch(
  () => [student.value, student.value.country] as const,
  ([current, country], [before, beforeCountry]) => {
    if (current === before && beforeCountry && country !== beforeCountry) current.state = ''
  },
)

const showIdentity = computed(() => ['identity', 'full', 'teammate'].includes(props.section))
const markRequired = computed(() => props.section !== 'teammate' || props.requiredTeammate)
// A group member (teammate) gives their school, year and location too.
const showProfile = computed(() => ['profile', 'full', 'teammate'].includes(props.section))
const showGuardian = computed(
  () =>
    ['guardian', 'full'].includes(props.section) ||
    (props.section === 'teammate' && props.allowGuardianDefer),
)
const guardianRequired = computed(() =>
  props.allowGuardianDefer ? !student.value.guardianDeferred : markRequired.value,
)

// Blank optional contact defers permission. Once started, validate the full contact.
watchEffect(() => {
  if (!props.allowGuardianDefer) return
  const { firstName, lastName, email } = student.value.guardian
  student.value.guardianDeferred = ![firstName, lastName, email].some((value) => value.trim())
}, { flush: 'sync' })
const safePrefix = computed(() => props.prefix.replace(/[^a-zA-Z0-9_-]/g, '-'))
const fieldId = (field: string) => `${safePrefix.value}-${field.replace(/\./g, '-')}`
const fieldError = (field: string) => props.errors[`${props.prefix}.${field}`]
</script>

<style scoped>
.student-editor {
  display: grid;
  gap: 30px;
}

/* A box's check, the whole row under it. */
.student-editor__note {
  --email-check-gap: -10px;
  grid-column: 1 / -1;
}

/* A box with its check's note under it, in one cell. */
.student-editor__cell {
  display: grid;
  align-content: start;
  min-width: 0;
}

.student-editor__grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 18px;
}

.guardian-editor {
  display: grid;
  gap: 22px;
}

.select-field {
  display: grid;
  align-content: start;
  gap: 7px;
}

.select-field > span {
  display: inline-flex;
  align-items: baseline;
  gap: 4px;
  color: var(--registration-ink);
  font-size: 0.9rem;
  font-weight: 600;
}

.select-field small {
  color: var(--registration-muted);
  font-size: 0.78rem;
  font-weight: 500;
}

/* Its error, red as every other box's: not the label's dark bold. */
.select-field > .student-editor__error {
  display: block;
  color: #982c27;
  font-size: 0.82rem;
  font-weight: 400;
  line-height: 1.35;
}

/* The shared box (app-input), as the text boxes beside it, in
   registration's colours. */
.app-select {
  border-color: var(--registration-field-line);
  outline: none;
  background: var(--white);
  color: var(--registration-ink);
}

.app-select:focus-within {
  border-color: var(--registration-green);
  box-shadow: 0 0 0 3px rgba(8, 116, 90, 0.14);
}

/* Its border and soft ring only: no outline. */
.select-field .app-select:has(.app-select__input:focus-visible) {
  outline: none;
}

.app-select:has([aria-invalid='true']) {
  border-color: #a93732;
}

.student-editor__error {
  color: #982c27;
  font-size: 0.82rem;
  line-height: 1.35;
}

.guardian-intro {
  display: grid;
  gap: 3px;
}

.guardian-intro strong {
  color: var(--registration-ink);
  font-size: 1.05rem;
  line-height: 1.6;
}

.guardian-intro small {
  color: var(--registration-muted);
  font-size: 0.82rem;
  line-height: 1.45;
}

@media (max-width: 620px) {
  .student-editor__grid {
    grid-template-columns: 1fr;
  }
}
</style>
