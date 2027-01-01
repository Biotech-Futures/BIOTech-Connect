<template>
  <!-- An email box's error (RegistrationTextField's error slot). When the
       address already has the account of whoever is registering, a link to
       sign in to it follows, carrying the address to the sign-in page. -->
  {{ error }}
  <template v-if="offersSignIn"
    ><RouterLink class="email-box-error__sign-in" :to="signIn">Sign in</RouterLink> instead</template
  >
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink } from 'vue-router'

import type { EmailBoxState } from '@/registration/emailFieldCheck'

const props = withDefaults(
  defineProps<{
    error?: string
    /** The box's check, for the address there now. */
    state?: EmailBoxState
  }>(),
  { error: undefined, state: undefined },
)

// Only beside the check's own message, never another error the box has.
const offersSignIn = computed(() => Boolean(props.state?.signIn) && props.error === props.state?.message)
const signIn = computed(() => ({ path: '/login', state: { email: props.state?.email ?? '' } }))
</script>

<style scoped>
/* A link, not part of the error: the form's green, underlined. */
.email-box-error__sign-in {
  color: var(--registration-green);
  font-weight: 700;
  text-decoration: underline;
}

.email-box-error__sign-in:hover {
  color: var(--registration-green-dark);
}
</style>
