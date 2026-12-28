// Pronouns: a listed choice, or Other with their own words. Needed when
// registering, or once signed in if we don't have them, as the server checks
// (apps/users/pronouns.py).
export const PRONOUN_OPTIONS = ['She/her', 'He/him', 'They/them', 'Other', 'Prefer not to answer'] as const

/** The choices. None saved shows as Not set where they're edited later,
 *  emptied again with the box's ×. */
export const PRONOUN_SELECT_OPTIONS = PRONOUN_OPTIONS.map((pronoun) => ({
  value: pronoun,
  label: pronoun === 'Other' ? 'I use a different term (please specify)' : pronoun,
}))
/** The same, where someone gives another person's. */
export const THEIR_PRONOUN_SELECT_OPTIONS = PRONOUN_OPTIONS.map((pronoun) => ({
  value: pronoun,
  label: pronoun === 'Other' ? 'They use a different term (please specify)' : pronoun,
}))
export const PRONOUN_PLACEHOLDER = 'Not set'

/** The choice is null once cleared with the ×. */
export type PronounDraft = { choice: string | null; other: string }

/** Saved pronouns as a choice: their own words come back under Other. */
export function pronounDraft(pronouns: string | null | undefined): PronounDraft {
  const value = (pronouns || '').trim()
  return !value || (PRONOUN_OPTIONS as readonly string[]).includes(value)
    ? { choice: value, other: '' }
    : { choice: 'Other', other: value }
}

/** The pronouns to save, or null when Other is chosen with nothing typed. */
export function pronounsToSave({ choice, other }: PronounDraft): string | null {
  if (choice !== 'Other') return choice || ''
  return other.trim() || null
}

/** A form's answer: the choice, and their own words when it's Other. */
export interface PronounAnswer {
  pronouns: string
  pronounsOther: string
}

/** What's missing from an answer, by field: one is needed, and it can be not to say. */
export const pronounErrors = ({ pronouns, pronounsOther }: PronounAnswer): Partial<Record<keyof PronounAnswer, string>> => {
  if (!pronouns) return { pronouns: 'Choose your pronouns.' }
  return pronouns === 'Other' && !pronounsOther.trim() ? { pronounsOther: 'Enter your pronouns.' } : {}
}
