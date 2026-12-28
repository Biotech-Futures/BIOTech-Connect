<template>
  <!-- Pronouns and a profile photo (optional), for whoever is registering
       themselves: a student, a mentor or a supervisor; and for anyone
       someone else registered, with their first password. -->
  <div class="profile-extras">
    <div v-if="askPronouns" class="profile-extras__grid">
      <RegistrationTextField
        :id="fieldId('pronouns')"
        v-model="pronouns"
        label="Pronouns"
        :options="PRONOUN_SELECT_OPTIONS"
        placeholder="Select pronouns"
        :error="fieldError('pronouns')"
        required
      />
      <RegistrationTextField
        v-if="pronouns === 'Other'"
        :id="fieldId('pronounsOther')"
        v-model="pronounsOther"
        label="Your pronouns"
        :max-length="100"
        :error="fieldError('pronounsOther')"
        required
      />
    </div>

    <div class="photo-field">
      <div class="photo-field__copy">
        <span :id="`${fieldId('profilePhoto')}-label`" class="photo-field__label"
          >Profile photo <small>(Optional)</small></span
        >
        <p>JPG, PNG, or WebP, up to 5 MB.</p>
        <!-- A button of our own: the browser's opens from its "No file chosen" too. -->
        <div class="photo-field__choose">
          <button
            :id="`${fieldId('profilePhoto')}-button`"
            type="button"
            class="btn btn-outline btn-sm"
            :aria-labelledby="`${fieldId('profilePhoto')}-label ${fieldId('profilePhoto')}-button`"
            :aria-invalid="Boolean(fieldError('profilePhoto'))"
            :aria-describedby="fieldError('profilePhoto') ? `${fieldId('profilePhoto')}-error` : undefined"
            @click="photoInput?.click()"
          >
            Choose File
          </button>
          <span>{{ previewUrl ? photoName || 'Photo chosen' : 'No file chosen' }}</span>
          <input
            :id="fieldId('profilePhoto')"
            ref="photoInput"
            type="file"
            accept="image/jpeg,image/png,image/webp"
            hidden
            @change="onPhotoChange"
          />
        </div>
        <span
          v-if="fieldError('profilePhoto')"
          :id="`${fieldId('profilePhoto')}-error`"
          class="profile-extras__error"
        >
          {{ fieldError('profilePhoto') }}
        </span>
      </div>
      <div v-if="previewUrl" class="photo-field__preview">
        <img :src="previewUrl" alt="Local profile photo preview" />
        <button type="button" @click="$emit('remove-photo')">Remove photo</button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'

import RegistrationTextField from '@/components/registration/RegistrationTextField.vue'
import { PRONOUN_SELECT_OPTIONS } from '@/utils/pronouns'

const props = withDefaults(
  defineProps<{
    /** Whose fields: their errors are under it, and their ids made from it. */
    prefix: string
    errors: Record<string, string>
    previewUrl?: string
    /** Not when they're on file already: only a photo then. */
    askPronouns?: boolean
  }>(),
  { previewUrl: '', askPronouns: true },
)

const emit = defineEmits<{
  'photo-selected': [file: File]
  'remove-photo': []
}>()
const pronouns = defineModel<string>('pronouns', { required: true })
const pronounsOther = defineModel<string>('pronounsOther', { required: true })

const safePrefix = computed(() => props.prefix.replace(/[^a-zA-Z0-9_-]/g, '-'))
const fieldId = (field: string) => `${safePrefix.value}-${field}`
const fieldError = (field: string) => props.errors[`${props.prefix}.${field}`]

const photoInput = ref<HTMLInputElement | null>(null)
const photoName = ref('')
const onPhotoChange = (event: Event) => {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  photoName.value = file.name
  emit('photo-selected', file)
  // So the same photo can be chosen again once it's removed.
  input.value = ''
}
</script>

<style scoped>
.profile-extras {
  padding-top: 26px;
  display: grid;
  gap: 22px;
  border-top: 1px solid var(--registration-line);
}

.profile-extras__grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 18px;
}

.profile-extras__error {
  color: #982c27;
  font-size: 0.82rem;
  line-height: 1.35;
}

.photo-field {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 24px;
}

.photo-field__copy {
  display: grid;
  gap: 7px;
}

.photo-field__label {
  color: var(--registration-ink);
  font-size: 0.9rem;
  font-weight: 600;
}

.photo-field__copy small {
  color: var(--registration-muted);
  font-weight: 500;
}

.photo-field__copy p {
  margin: 0;
  color: var(--registration-muted);
  font-size: 0.82rem;
  line-height: 1.45;
}

.photo-field__choose {
  display: flex;
  align-items: center;
  gap: 10px;
  color: var(--registration-muted);
  font-size: 0.82rem;
}

.photo-field__choose span {
  min-width: 0;
  overflow-wrap: anywhere;
}

.photo-field__choose button {
  flex: 0 0 auto;
  min-height: 44px;
}

.photo-field__preview {
  flex: 0 0 auto;
  display: grid;
  justify-items: center;
  gap: 6px;
}

.photo-field__preview img {
  width: 78px;
  height: 78px;
  border-radius: 50%;
  object-fit: cover;
  border: 2px solid #d4e2dc;
}

.photo-field__preview button {
  padding: 3px;
  border: 0;
  background: transparent;
  color: var(--registration-green-dark);
  font: inherit;
  font-size: 0.78rem;
  font-weight: 750;
  text-decoration: underline;
  text-underline-offset: 3px;
  cursor: pointer;
}

@media (max-width: 620px) {
  .profile-extras__grid {
    grid-template-columns: 1fr;
  }

  .photo-field {
    flex-direction: column;
  }
}
</style>
