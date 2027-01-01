/** Whether a supervisor is a teacher or a parent, as registering asks. */
export const SUPERVISOR_RELATIONSHIP_OPTIONS = [
  { value: 'teacher', label: 'Teacher' },
  { value: 'parent', label: 'Parent' },
]

/** As it reads; '' when it isn't known. */
export const supervisorRelationshipLabel = (relationship: string | null | undefined) =>
  SUPERVISOR_RELATIONSHIP_OPTIONS.find(({ value }) => value === relationship)?.label ?? ''
