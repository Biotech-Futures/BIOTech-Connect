import { mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import ConfirmEmail from '../ConfirmEmail.vue'

const asked = { email: 'jordan@example.com', sent: true, resendIn: 60 }
const mountIt = (props = {}) =>
  mount(ConfirmEmail, { props: { asked, busy: false, error: '', ...props }, attachTo: document.body })

describe('ConfirmEmail', () => {
  beforeEach(() => vi.useFakeTimers())
  afterEach(() => {
    vi.useRealTimers()
    document.body.innerHTML = ''
  })

  it('says where the code went, and is ready to type it', () => {
    const wrapper = mountIt()
    expect(wrapper.text()).toContain("We've sent a 6-digit code to jordan@example.com.")
    expect(wrapper.text()).toContain('Keep this page open.')
    expect(document.activeElement?.id).toBe('registration-code')
    wrapper.unmount()
  })

  it('takes digits alone, and confirms by itself once there are six', async () => {
    const wrapper = mountIt()
    const box = wrapper.get<HTMLInputElement>('#registration-code')
    await box.setValue('12a3')
    expect(box.element.value).toBe('123')
    expect(wrapper.emitted('confirm')).toBeUndefined()
    await box.setValue('123456')
    expect(wrapper.emitted('confirm')).toEqual([['123456']])
    wrapper.unmount()
  })

  it('takes a code pasted with a space in it', async () => {
    const wrapper = mountIt()
    await wrapper.get('#registration-code').trigger('paste', { clipboardData: { getData: () => ' 123 456 ' } })
    expect(wrapper.emitted('confirm')).toEqual([['123456']])
    wrapper.unmount()
  })

  it('asks for all six digits, and shows why a code was refused', async () => {
    const wrapper = mountIt()
    await wrapper.get('form').trigger('submit')
    expect(wrapper.get('[role="alert"]').text()).toBe('Enter the 6-digit code from the email.')
    expect(wrapper.emitted('confirm')).toBeUndefined()
    await wrapper.get('#registration-code').setValue('1')
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    await wrapper.setProps({ error: "That code isn't right." })
    expect(wrapper.get('[role="alert"]').text()).toBe("That code isn't right.")
    expect(wrapper.get('#registration-code').attributes('aria-invalid')).toBe('true')
    wrapper.unmount()
  })

  it('counts down to sending it again', async () => {
    const wrapper = mountIt()
    const again = wrapper.get<HTMLButtonElement>('[data-test="send-code-again"]')
    expect(again.text()).toBe('Send again in 1:00')
    expect(again.element.disabled).toBe(true)
    await vi.advanceTimersByTimeAsync(15_000)
    expect(again.text()).toBe('Send again in 0:45')
    await vi.advanceTimersByTimeAsync(45_000)
    expect(again.text()).toBe('Send again')
    await again.trigger('click')
    expect(wrapper.emitted('resend')).toHaveLength(1)

    await wrapper.setProps({ asked: { ...asked } })
    expect(wrapper.get('[role="status"]').text()).toBe("We've sent the code again.")
    expect(again.text()).toBe('Send again in 1:00')

    // Asked for too often: not sent, and it says so.
    await wrapper.setProps({ asked: { ...asked, sent: false, resendIn: 600 } })
    expect(wrapper.get('[role="status"]').text()).toContain("we haven't sent another")
    expect(again.text()).toBe('Send again in 10:00')
    wrapper.unmount()
  })

  it('goes back to change the address, but nothing twice while it waits', async () => {
    const wrapper = mountIt()
    await wrapper.get('[data-test="change-email"]').trigger('click')
    expect(wrapper.emitted('change')).toHaveLength(1)
    await wrapper.setProps({ busy: true })
    await wrapper.get('form').trigger('submit')
    expect(wrapper.emitted('confirm')).toBeUndefined()
    expect(wrapper.findAll('button').every((button) => (button.element as HTMLButtonElement).disabled)).toBe(true)
    wrapper.unmount()
  })
})
