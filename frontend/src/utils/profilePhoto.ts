// The profile photos the site takes, as the backend checks them
// (apps.users.profile_images): PNG, JPEG or WebP, under 5 MB.
import { buildSessionHeaders, ensureCsrfCookie } from '@/utils/csrf'

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000'

const PHOTO_TYPES = ['image/png', 'image/jpeg', 'image/webp']
const PHOTO_MAX_BYTES = 5 * 1024 * 1024

/** For a file box's accept. */
export const PROFILE_PHOTO_ACCEPT = PHOTO_TYPES.join(',')

export const PROFILE_PHOTO_PROBLEM = 'Choose a PNG, JPEG, or WebP image smaller than 5 MB.'

/** Save the signed-in user's own photo: whether it was. */
export async function saveOwnPhoto(file: File): Promise<boolean> {
  try {
    if (!(await ensureCsrfCookie(API_BASE_URL))) return false
    const body = new FormData()
    body.append('image', file)
    const response = await fetch(`${API_BASE_URL}/api/v1/users/me/profile-image/`, {
      method: 'POST',
      credentials: 'include',
      headers: buildSessionHeaders({ includeCSRF: true, isFormData: true }),
      body,
    })
    return response.ok
  } catch {
    return false
  }
}

export const isProfilePhoto = (file: File) => PHOTO_TYPES.includes(file.type) && file.size <= PHOTO_MAX_BYTES
