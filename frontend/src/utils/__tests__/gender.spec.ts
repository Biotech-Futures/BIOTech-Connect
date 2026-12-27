import { describe, expect, it } from 'vitest'

import { GENDER_NOTE, GENDER_OPTIONS, GENDER_OTHER, GENDER_QUESTION, genderDraft, genderErrors, genderToSave } from '../gender'

describe('gender', () => {
  // The ABS standard question (2020), word for word: numbers are only
  // comparable while it is, so a change here should be a change there.
  it('asks the Australian Bureau of Statistics\' standard question', () => {
    expect(GENDER_QUESTION).toBe('How do you describe your gender?')
    expect(GENDER_NOTE).toBe(
      'Gender refers to current gender, which may be different to sex recorded at birth and may be different to what is indicated on legal documents.',
    )
    expect(GENDER_OPTIONS).toEqual([
      'Man or male',
      'Woman or female',
      'Non-binary',
      'I use a different term (please specify)',
      'Prefer not to answer',
    ])
  })

  it('needs an answer, and their term when they choose to give one', () => {
    expect(genderErrors({ gender: '', genderOther: '' })).toEqual({ gender: 'Choose an answer.' })
    expect(genderErrors({ gender: GENDER_OTHER, genderOther: ' ' })).toEqual({ genderOther: 'Enter the term you use.' })
    expect(genderErrors({ gender: 'Prefer not to answer', genderOther: '' })).toEqual({})
  })

  it('brings their own term back under its choice', () => {
    expect(genderDraft('Agender')).toEqual({ choice: GENDER_OTHER, other: 'Agender' })
    expect(genderDraft('Non-binary')).toEqual({ choice: 'Non-binary', other: '' })
    expect(genderToSave({ choice: GENDER_OTHER, other: ' Agender ' })).toBe('Agender')
    expect(genderToSave({ choice: GENDER_OTHER, other: '' })).toBeNull()
  })
})
