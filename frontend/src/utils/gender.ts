// Gender: a listed choice, or their own term. Asked to report on who takes
// part, and shown only to admins. The question, its note, the choices and their
// order are word for word the Australian Bureau of Statistics' standard question
// (Standard for Sex, Gender, Variations of Sex Characteristics and Sexual
// Orientation Variables, 2020), so the numbers compare with other Australian
// ones: don't reword them. The backend checks the same choices
// (apps/users/gender.py).
export const GENDER_QUESTION = 'How do you describe your gender?'
export const GENDER_NOTE =
  'Gender refers to current gender, which may be different to sex recorded at birth and may be different to what is indicated on legal documents.'
export const GENDER_OTHER = 'I use a different term (please specify)'
export const GENDER_OPTIONS = ['Man or male', 'Woman or female', 'Non-binary', GENDER_OTHER, 'Prefer not to answer'] as const

export const GENDER_SELECT_OPTIONS = GENDER_OPTIONS.map((gender) => ({ value: gender, label: gender }))

/** The question about a student, asked of who registers them: the standard's
 *  own "they" wording. What's sent and saved is the same. */
export const THEIR_GENDER_QUESTION = 'How do they describe their gender?'
export const THEIR_GENDER_SELECT_OPTIONS = GENDER_OPTIONS.map((gender) => ({
  value: gender,
  label: gender === GENDER_OTHER ? 'They use a different term (please specify)' : gender,
}))

/** The choice is null once cleared with the ×. */
export type GenderDraft = { choice: string | null; other: string }

/** A saved gender as a choice: their own term comes back under its choice. */
export function genderDraft(gender: string | null | undefined): GenderDraft {
  const value = (gender || '').trim()
  return !value || (GENDER_OPTIONS as readonly string[]).includes(value)
    ? { choice: value, other: '' }
    : { choice: GENDER_OTHER, other: value }
}

/** The gender to save, or null when their own term is chosen with none typed. */
export function genderToSave({ choice, other }: GenderDraft): string | null {
  if (choice !== GENDER_OTHER) return choice || ''
  return other.trim() || null
}

/** A form's answer: the choice, and their own term when they chose to type it. */
export interface GenderAnswer {
  gender: string
  genderOther: string
}

/** What's missing from an answer, by field: one is needed, and it can be not to say. */
export const genderErrors = ({ gender, genderOther }: GenderAnswer): Partial<Record<keyof GenderAnswer, string>> => {
  if (!gender) return { gender: 'Choose an answer.' }
  return gender === GENDER_OTHER && !genderOther.trim() ? { genderOther: 'Enter the term you use.' } : {}
}
