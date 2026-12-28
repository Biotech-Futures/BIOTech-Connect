import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { routerKey } from 'vue-router'

import { appSelectLabels, pickAppSelect } from '@/__tests__/appSelect'
import { useAuthStore } from '@/stores/auth'
import { rememberReturnTo } from '@/utils/postLoginRedirect'
import PronounsPage from '@/views/PronounsPage.vue'

const router = { replace: vi.fn(), resolve: () => ({ matched: [{ path: '/profile' }] }) }
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status })
const posts = (send: ReturnType<typeof vi.fn>) =>
  send.mock.calls.filter(([, init]) => (init as RequestInit | undefined)?.method === 'POST')

// Someone who's just set their password, and the server's answer to theirs.
const open = async (answer: () => Response, needed = true, more: object = {}) => {
  const send = vi.fn(async (_url: string, init?: RequestInit) =>
    init?.method === 'POST' || init?.method === 'PUT' ? answer() : json({ csrfToken: 'csrf' }))
  vi.stubGlobal('fetch', send)
  useAuthStore().loginWithUser({ id: 7, current_role_name: 'student', needs_pronouns: needed, ...more } as never)
  const wrapper = mount(PronounsPage, { global: { provide: { [routerKey as symbol]: router } } })
  await flushPromises()
  return { wrapper, send }
}
const save = async (wrapper: Awaited<ReturnType<typeof open>>['wrapper']) => {
  await wrapper.get('form').trigger('submit')
  await flushPromises()
}

beforeEach(() => {
  setActivePinia(createPinia())
  router.replace.mockClear()
  localStorage.clear()
})
afterEach(() => vi.unstubAllGlobals())

it('asks just for their pronouns, saves them and opens the page they were going to', async () => {
  rememberReturnTo('/profile')
  const { wrapper, send } = await open(() => json({ id: 7, pronouns: 'xe/xem', needs_pronouns: false }))
  expect(router.replace).not.toHaveBeenCalled()
  expect(await appSelectLabels(wrapper, '#pronouns')).toEqual([
    'She/her', 'He/him', 'They/them', 'I use a different term (please specify)', 'Prefer not to answer',
  ])
  await save(wrapper)
  expect(wrapper.text()).toContain('Choose your pronouns.')

  await pickAppSelect(wrapper, '#pronouns', 'I use a different term (please specify)')
  await save(wrapper)
  expect(wrapper.text()).toContain('Enter your pronouns.')
  expect(posts(send)).toEqual([])

  await wrapper.get('#pronounsOther').setValue('xe/xem')
  await save(wrapper)
  const [url, init] = posts(send)[0]!
  expect(String(url)).toContain('/api/v1/users/me/pronouns/')
  expect(JSON.parse(String((init as RequestInit).body))).toEqual({ pronouns: 'Other', pronounsOther: 'xe/xem' })
  expect(useAuthStore().user).toMatchObject({ pronouns: 'xe/xem', needs_pronouns: false })
  expect(router.replace).toHaveBeenCalledWith('/profile')
})

it('says when they could not be saved, and stays', async () => {
  const { wrapper } = await open(() => json({ error: 'Please try again later.', code: 'error', request_id: 'x' }, 500))
  await pickAppSelect(wrapper, '#pronouns', 'They/them')
  await save(wrapper)
  expect(wrapper.find('[role="alert"]').exists()).toBe(true)
  expect(router.replace).not.toHaveBeenCalled()
})

it("asks a student for their guardian first when it's missing, and saves both", async () => {
  const { wrapper, send } = await open(() => json({ id: 7, needs_pronouns: false }), true, { needs_guardian: true, pg_firstname: 'Pat' })
  const html = wrapper.html()
  expect(html.indexOf('id="guardian-email"')).toBeGreaterThan(-1)
  expect(html.indexOf('id="guardian-email"')).toBeLessThan(html.indexOf('id="pronouns"'))
  expect(wrapper.get<HTMLInputElement>('#guardian-first-name').element.value).toBe('Pat')
  await pickAppSelect(wrapper, '#pronouns', 'They/them')
  await save(wrapper)
  expect(wrapper.text()).toContain("Enter your guardian's last name.")
  expect(wrapper.text()).toContain("Enter your guardian's email.")
  const sent = () => send.mock.calls.filter(([, init]) => ['PUT', 'POST'].includes(String(init?.method)))
  expect(sent()).toEqual([])

  await wrapper.get('#guardian-last-name').setValue('Lee')
  await wrapper.get('#guardian-email').setValue('Pat@Example.com')
  await save(wrapper)
  expect(sent().map(([url, init]) => [url.split('/').at(-2), JSON.parse(String(init!.body))])).toEqual([
    ['guardian', { first_name: 'Pat', last_name: 'Lee', email: 'pat@example.com' }],
    ['pronouns', { pronouns: 'They/them', pronounsOther: '' }],
  ])
  expect(router.replace).toHaveBeenCalledTimes(1)
})

it("doesn't fill in the student's own name as their guardian's", async () => {
  const own = { needs_guardian: true, first_name: 'Alex', last_name: 'Lee', pg_firstname: 'Alex', pg_lastname: 'Lee', pg_email: null }
  const { wrapper } = await open(() => json({}), true, own)
  expect(wrapper.get<HTMLInputElement>('#guardian-first-name').element.value).toBe('')
  expect(wrapper.get<HTMLInputElement>('#guardian-last-name').element.value).toBe('')
})

it("says by its box what's wrong with their guardian, and saves nothing else", async () => {
  const OWN = "Enter your parent or guardian's email, not your own."
  const { wrapper, send } = await open(
    () => json({ error: OWN, code: 'invalid', request_id: 'x', fields: { email: [OWN] } }, 400), true,
    { needs_guardian: true, pg_firstname: 'Pat', pg_lastname: 'Lee' },
  )
  await wrapper.get('#guardian-email').setValue('me@example.com')
  await pickAppSelect(wrapper, '#pronouns', 'They/them')
  await save(wrapper)
  expect(wrapper.get('#guardian-email-error').text()).toBe(OWN)
  expect(posts(send)).toEqual([])
  expect(router.replace).not.toHaveBeenCalled()
})

it('asks for just their pronouns when we have their guardian', async () => {
  const { wrapper } = await open(() => json({}))
  expect(wrapper.get('h1').text()).toBe('Your pronouns')
  expect(wrapper.find('#guardian-email').exists()).toBe(false)
})

it('asks for just their guardian when we have their pronouns', async () => {
  const { wrapper, send } = await open(
    () => json({ id: 7 }), false, { needs_guardian: true, pg_firstname: 'Pat', pg_lastname: 'Lee' },
  )
  expect(router.replace).not.toHaveBeenCalled()
  expect(wrapper.find('#pronouns').exists()).toBe(false)
  expect(wrapper.text()).not.toMatch(/pronouns/i)
  await wrapper.get('#guardian-email').setValue('pat@example.com')
  await save(wrapper)
  expect(send.mock.calls.filter(([, init]) => init?.method === 'PUT')).toHaveLength(1)
  expect(posts(send)).toEqual([])
  expect(router.replace).toHaveBeenCalledTimes(1)
})

it('lets them log out instead', async () => {
  const { wrapper } = await open(() => json({}))
  await wrapper.findAll('button').find((button) => button.text() === 'Log out')!.trigger('click')
  await flushPromises()
  expect(useAuthStore().user).toBeNull()
  expect(router.replace).toHaveBeenCalledWith('/login')
})

it('asks nothing of someone whose pronouns we have', async () => {
  await open(() => json({}), false)
  expect(router.replace).toHaveBeenCalledWith('/dashboard')
})
