// An email box's error, and its "Sign in instead" link through to the sign-in page.
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createRouter, createWebHashHistory } from 'vue-router'

import EmailBoxError from '../EmailBoxError.vue'
import LoginPage from '@/views/LoginPage.vue'

const MESSAGE = 'An account with this email already exists.'
const state = { email: 'mine@example.test', status: 'hard' as const, message: MESSAGE, signIn: true }

beforeEach(() => {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ csrfToken: 'csrf' }))))
})
afterEach(() => vi.unstubAllGlobals())

const mountAt = async (error: string) => {
  const router = createRouter({
    history: createWebHashHistory(),
    routes: [
      { path: '/register', name: 'register', component: { components: { EmailBoxError }, data: () => ({ error, state }), template: '<EmailBoxError :error="error" :state="state" />' } },
      { path: '/login', name: 'login', component: LoginPage },
    ],
  })
  await router.push('/register')
  const wrapper = mount({ template: '<router-view />' }, { global: { plugins: [createPinia(), router] } })
  await flushPromises()
  return { router, wrapper }
}

describe('EmailBoxError', () => {
  it('opens the sign-in page with the address filled in, and not in the web address', async () => {
    const { router, wrapper } = await mountAt(MESSAGE)

    // Only "Sign in" is the link.
    const link = wrapper.get('a')
    expect(link.text()).toBe('Sign in')
    expect(link.element.parentElement!.textContent!.replace(/\s+/g, ' ').trim()).toBe(`${MESSAGE} Sign in instead`)
    await wrapper.get('a').trigger('click')
    await vi.waitFor(() => expect(router.currentRoute.value.name).toBe('login'))
    await flushPromises()

    expect((wrapper.get('#login-email').element as HTMLInputElement).value).toBe('mine@example.test')
    expect(window.location.href).not.toContain('mine')
  })

  it('offers nothing beside another error', async () => {
    const { wrapper } = await mountAt('Enter a valid email address.')

    expect(wrapper.text()).toBe('Enter a valid email address.')
    expect(wrapper.find('a').exists()).toBe(false)
  })
})
