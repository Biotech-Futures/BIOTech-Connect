<template>
  <!-- Gender, in the ABS standard question's words (utils/gender.ts), with a
       box for their own term when they choose to type it. Each the whole row
       of the grid around them (display: contents), as the note is long, but
       its box half of it, as the boxes under it. -->
  <div class="gender-fields">
    <RegistrationTextField
      :id="`${id}-gender`"
      v-model="gender"
      :label="GENDER_QUESTION"
      :description="GENDER_NOTE"
      :options="GENDER_SELECT_OPTIONS"
      placeholder="Please select one"
      hint="Used to report on who takes part. Only admins can see it."
      :error="errors.gender"
      required
      wide
    />
    <RegistrationTextField
      v-if="gender === GENDER_OTHER"
      :id="`${id}-genderOther`"
      v-model="genderOther"
      label="The term you use"
      :max-length="100"
      :error="errors.genderOther"
      required
      wide
    />
  </div>
</template>

<script setup lang="ts">
import RegistrationTextField from '@/components/registration/RegistrationTextField.vue'
import { GENDER_NOTE, GENDER_OTHER, GENDER_QUESTION, GENDER_SELECT_OPTIONS, type GenderAnswer } from '@/utils/gender'

defineProps<{
  id: string
  errors: Partial<Record<keyof GenderAnswer, string>>
}>()
const gender = defineModel<string>('gender', { required: true })
const genderOther = defineModel<string>('genderOther', { required: true })
</script>

<style scoped>
.gender-fields {
  display: contents;
}

/* One of the grid's two columns (18px between them), but room for the
   longest choice. */
.gender-fields :deep(.app-input) {
  max-width: min(var(--app-input-max-width), max(320px, calc(50% - 9px)));
}

/* One column there, as the boxes under it. */
@media (max-width: 620px) {
  .gender-fields :deep(.app-input) {
    max-width: var(--app-input-max-width);
  }
}
</style>
