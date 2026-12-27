/**
 * A supervisor's groups, to put a student in as they're registered (Register
 * one student's Assign to Group). An admin asks for those of the supervisor
 * they chose. The server checks the group again as the student's saved.
 */
import { apiErrorFromResponse } from '@/utils/apiError'

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000'

/** A group's most students. */
export const GROUP_MAX_STUDENTS = 5

export interface RegistrationGroup {
  id: number
  name: string
  students: number
  /** Has 5 students already: can't be chosen. */
  full: boolean
  /** Its Area(s) of Interest, which the student gets. */
  interests: string[]
}

export async function fetchRegistrationGroups(supervisorEmail = ''): Promise<RegistrationGroup[]> {
  const query = supervisorEmail ? `?${new URLSearchParams({ supervisor: supervisorEmail })}` : ''
  const response = await fetch(`${API_BASE_URL}/api/v1/registration/groups/${query}`, {
    credentials: 'include',
    headers: { Accept: 'application/json' },
  })
  if (!response.ok) throw await apiErrorFromResponse(response, 'The groups could not be loaded.')
  const groups: unknown = await response.json()
  return Array.isArray(groups) ? (groups as RegistrationGroup[]) : []
}
