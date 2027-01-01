import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { routerKey } from 'vue-router'

import SetPasswordPage from '@/views/SetPasswordPage.vue'
import { heldRegistrationPassword, holdRegistrationPassword } from '@/registration/registrationPassword'
import { useAuthStore } from '@/stores/auth'

const router = {
  replace: vi.fn(),
  push: vi.fn(),
  resolve: vi.fn(() => ({ matched: [] })),
  // ?token= when opened from a registration email.
  currentRoute: { value: { query: {} as Record<string, string> } },
}

const mountPage = (props: { registration?: boolean } = {}) =>
  mount(SetPasswordPage, {
    props,
    global: {
      provide: { [routerKey as symbol]: router },
      stubs: { RouterLink: { props: ['to'], template: '<a :href="to"><slot /></a>' } },
    },
  })

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status })

// The requests the page made: each one's address, method and body.
const calls = (send: ReturnType<typeof vi.fn>) =>
  send.mock.calls.map(([url, init]) => ({
    url: String(url),
    method: (init as RequestInit | undefined)?.method ?? 'GET',
    body: (init as RequestInit | undefined)?.body ? JSON.parse(String((init as RequestInit).body)) : null,
  }))

const choosePassword = async (wrapper: ReturnType<typeof mountPage>, password = 'a-good-password') => {
  await wrapper.get('#new-password').setValue(password)
  await wrapper.get('#confirm-password').setValue(password)
}

beforeEach(() => {
  setActivePinia(createPinia())
  sessionStorage.clear()
  router.replace.mockClear()
  router.currentRoute.value.query = {}
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('straight after registering', () => {
  it('needs the registration\'s token', async () => {
    mountPage({ registration: true })
    await flushPromises()
    expect(router.replace).toHaveBeenCalledWith('/login')
  })

  it.each([
    ['student', '/profile'],
    ['supervisor', '/supervisor/registration'],
  ])('sets a %s password, signs them in and opens %s', async (role, destination) => {
    holdRegistrationPassword('signed-token', false)
    const send = vi.fn(async (url: string) =>
      String(url).includes('/registration/password/')
        ? json({ signedIn: true, csrfToken: 'rotated' })
        : json({ id: 7, email: 'jordan@example.com', current_role_name: role, must_change_password: false }),
    )
    vi.stubGlobal('fetch', send)
    const wrapper = mountPage({ registration: true })
    await flushPromises()
    expect(wrapper.text()).toContain('Create a password for your account.')
    // Not signed in yet: nothing to log out of.
    expect(wrapper.text()).not.toContain('Log out')

    await choosePassword(wrapper)
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(calls(send)[0]).toMatchObject({
      url: expect.stringContaining('/api/v1/registration/password/'),
      method: 'POST',
      body: { token: 'signed-token', password: 'a-good-password' },
    })
    expect(calls(send).some((call) => call.url.includes('/api/v1/users/me/'))).toBe(true)
    expect(router.replace).toHaveBeenCalledWith(destination)
    // Used: let go.
    expect(heldRegistrationPassword()).toBeNull()
  })

  it('tells a mentor they sign in once activated', async () => {
    holdRegistrationPassword('signed-token', true)
    vi.stubGlobal('fetch', vi.fn(async () => json({ signedIn: false })))
    const wrapper = mountPage({ registration: true })
    await flushPromises()
    await choosePassword(wrapper)
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.text()).toContain('Your password is set. You can sign in with it once your account is activated.')
    expect(wrapper.get('a.primary-action').attributes('href')).toBe('/login')
    expect(router.replace).not.toHaveBeenCalled()
  })

  it('checks the password, and shows what the server says', async () => {
    holdRegistrationPassword('signed-token', false)
    const send = vi.fn(async () =>
      json({ error: 'This link to set your password has expired.', code: 'invalid', request_id: 'x' }, 400),
    )
    vi.stubGlobal('fetch', send)
    const wrapper = mountPage({ registration: true })
    await flushPromises()
    await wrapper.get('#new-password').setValue('a-good-password')
    await wrapper.get('#confirm-password').setValue('another-password')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('.error-message').text()).toBe('The two passwords do not match.')
    expect(send).not.toHaveBeenCalled()

    await choosePassword(wrapper)
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('.error-message').text()).toBe('This link to set your password has expired.')
    expect(router.replace).not.toHaveBeenCalled()
  })
})

describe('from a registration email', () => {
  const EXPIRED = 'This link to set your password has expired. Sign in with your email to set one.'
  const opened = () => {
    router.currentRoute.value.query = { token: 'emailed-token' }
    const wrapper = mountPage({ registration: true })
    return wrapper
  }

  it('asks for just a password, and to agree to the policies, then opens their profile', async () => {
    const send = vi.fn(async (url: string, init?: RequestInit) => {
      if (String(url).includes('/registration/password/')) {
        return init?.method === 'POST' ? json({ signedIn: true, csrfToken: 'rotated' }) : json({ needsPolicies: true })
      }
      return json({ id: 7, must_change_password: false, needs_guardian: true, needs_pronouns: true })
    })
    vi.stubGlobal('fetch', send)
    const wrapper = opened()
    await flushPromises()
    expect(calls(send)[0]).toMatchObject({ url: expect.stringContaining('token=emailed-token'), method: 'GET' })
    expect(wrapper.get('h1').text()).toBe('Complete your registration')
    // Their guardian and pronouns are asked for on the next page (PronounsPage).
    expect(wrapper.text()).not.toMatch(/step|guardian|pronouns|photo/i)
    expect(wrapper.findAll('input')).toHaveLength(3)

    // The policies, agreed to before anything is sent.
    await choosePassword(wrapper)
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('.policies-agree__error').text()).toBe('Agree to the BIOTech Futures policies to continue.')
    expect(calls(send).some((call) => call.method === 'POST')).toBe(false)

    await wrapper.get('[data-test="policies-agree"]').setValue(true)
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(calls(send).find((call) => call.method === 'POST')).toMatchObject({
      url: expect.stringContaining('/api/v1/registration/password/'),
    })
    expect(calls(send).find((call) => call.method === 'POST')!.body).toEqual({
      token: 'emailed-token', password: 'a-good-password', policiesAgreed: true,
    })
    // The site asks for those before that opens (router/index.ts).
    expect(router.replace).toHaveBeenCalledWith('/profile')
  })

  it('leaves the policies out when they are agreed to', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => json({ needsPolicies: false })))
    const wrapper = opened()
    await flushPromises()
    expect(wrapper.find('[data-test="policies-agree"]').exists()).toBe(false)
    expect(wrapper.find('#new-password').exists()).toBe(true)
  })

  it('says so when the link has expired, and offers sign in', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => json({ error: EXPIRED, code: 'invalid', request_id: 'x' }, 400)))
    const wrapper = opened()
    await flushPromises()
    expect(wrapper.text()).toContain(EXPIRED)
    expect(wrapper.find('form').exists()).toBe(false)
    expect(wrapper.get('a.primary-action').attributes('href')).toBe('/login')
    expect(router.replace).not.toHaveBeenCalled()
  })
})

describe('first sign-in', () => {
  const signedIn = (user: Record<string, unknown>) => {
    useAuthStore().user = {
      id: 3, email: 'pupil@example.com', first_name: 'Pip', last_name: 'Pupil',
      must_change_password: true, ...user,
    } as never
  }

  it('sets just their password, even without their guardian on file', async () => {
    signedIn({ current_role_name: 'student', pg_firstname: '', pg_lastname: '', pg_email: null })
    const send = vi.fn(async (url: string) =>
      String(url).includes('/services/csrf/')
        ? json({ csrfToken: 'csrf' })
        : json({ id: 3, email: 'pupil@example.com', current_role_name: 'student', must_change_password: false }),
    )
    vi.stubGlobal('fetch', send)
    const wrapper = mountPage()
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('Complete your registration')
    expect(wrapper.text()).not.toMatch(/guardian|step/i)
    expect(wrapper.text()).toContain('Log out')
    await choosePassword(wrapper)
    await wrapper.get('[data-test="policies-agree"]').setValue(true)
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(calls(send).filter((call) => call.method !== 'GET')).toEqual([
      {
        url: expect.stringContaining('/api/v1/set-password/'),
        method: 'POST',
        body: { password: 'a-good-password', policiesAgreed: true },
      },
    ])
    expect(router.replace).toHaveBeenCalledWith('/profile')
  })

  it('asks for the policies only of someone registered by others who has not agreed', () => {
    for (const [user, asked] of [
      [{ current_role_name: 'student', pg_firstname: 'T', pg_lastname: 'P', pg_email: 't@example.com' }, true],
      [{ current_role_name: 'supervisor' }, true],
      [{ current_role_name: 'student', pg_firstname: 'T', pg_lastname: 'P', pg_email: 't@example.com',
        policies_agreed_at: '2026-10-20T00:00:00Z' }, false],
      [{ current_role_name: 'admin' }, false],
    ] as const) {
      setActivePinia(createPinia())
      signedIn(user)
      const wrapper = mountPage()
      expect(wrapper.find('[data-test="policies-agree"]').exists()).toBe(asked)
      // An admin is only setting a password; everyone else is completing their registration.
      expect(wrapper.get('h1').text()).toBe(user.current_role_name === 'admin' ? 'Set your password' : 'Complete your registration')
      wrapper.unmount()
    }
  })
})
