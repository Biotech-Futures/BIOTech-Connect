// The registration page's email boxes, checked as each is left and as its step's
// Continue is pressed (registration/emailFieldCheck): a hard problem is the
// box's error; a warning is ticked under it. Either keeps its step from going on.
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import RegistrationPage from '@/views/RegistrationPage.vue'
import { configuredRegistrationGateway } from '@/registration/httpRegistrationGateway'
import { REGISTRATION_GATEWAY_KEY } from '@/registration/registrationGateway'
import { resetCsrfToken } from '@/utils/csrf'

vi.mock('vue-router', async (importOriginal) => ({
  ...(await importOriginal<typeof import('vue-router')>()),
  useRouter: () => ({ push: vi.fn() }),
}))

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status })

// The field check's answers, by address (or a School box's school); anything else is fine.
let answers: Record<string, unknown> = {}
// Each check the page asked for, as sent.
interface CheckRequest {
  journey?: string
  fields: Array<{ field: string; email?: string; school?: string }>
}
let checks: CheckRequest[] = []
let pendingFieldResponse: Promise<void> | undefined
// What Submit answers.
const STOP = { error: 'Stop here.', code: 'invalid', request_id: 'x' }
let refusal: unknown = STOP

beforeEach(() => {
  refusal = STOP
  sessionStorage.clear()
  resetCsrfToken()
  answers = {}
  checks = []
  pendingFieldResponse = undefined
  vi.stubGlobal('scrollTo', vi.fn())
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    const path = String(url)
    if (path.includes('/services/csrf/')) return json({ csrfToken: 'csrf' })
    if (path.includes('/registration/email-check/field/')) {
      const body = JSON.parse(String(init?.body)) as CheckRequest
      checks.push(body)
      await pendingFieldResponse
      const field = body.fields[0]!
      return json({ results: { [field.field]: answers[field.email || field.school || ''] ?? { ok: true } } })
    }
    if (/\/registration(\/|$)/.test(path) && init?.method === 'POST') {
      return json(refusal, 400)
    }
    return json({})
  }))
})

afterEach(() => vi.unstubAllGlobals())

const mountPage = () =>
  mount(RegistrationPage, {
    props: { mode: 'canonical' },
    global: {
      plugins: [createPinia()],
      // The page's own gateway, over the stubbed network.
      provide: { [REGISTRATION_GATEWAY_KEY as symbol]: configuredRegistrationGateway(undefined, 'http://localhost:8000') },
      stubs: { RouterLink: { props: ['to'], template: '<a :href="to"><slot /></a>' } },
    },
  })

const clickButton = async (wrapper: VueWrapper, label: string) => {
  const button = wrapper.findAll('button').find((candidate) => candidate.text().includes(label))
  expect(button, `button containing "${label}"`).toBeDefined()
  await button!.trigger('click')
  await flushPromises()
}

const leave = async (wrapper: VueWrapper, selector: string, value: string) => {
  await wrapper.get(selector).setValue(value)
  await wrapper.get(selector).trigger('blur')
  await flushPromises()
}

// Continue: the step's form, submitted.
const continueStep = async (wrapper: VueWrapper) => {
  await wrapper.get('form').trigger('submit')
  await flushPromises()
}

const step = (wrapper: VueWrapper) => (wrapper.vm as unknown as { currentStep: number }).currentStep

describe('a student registering on their own', () => {
  const start = async () => {
    const wrapper = mountPage()
    await clickButton(wrapper, 'Student')
    await clickButton(wrapper, "I don't have a group")
    await wrapper.get('#studentIndividual-student-firstName').setValue('Jo')
    await wrapper.get('#studentIndividual-student-lastName').setValue('Lee')
    return wrapper
  }

  it('checks an email silently, then shows a hard problem and blocks the step', async () => {
    answers['taken@example.test'] = {
      ok: false, severity: 'hard', code: 'email_taken', message: 'An account with this email already exists.',
    }
    const wrapper = await start()

    let finishCheck!: () => void
    pendingFieldResponse = new Promise<void>((resolve) => { finishCheck = resolve })
    await leave(wrapper, '#studentIndividual-student-email', 'taken@example.test')
    expect(checks[0]).toMatchObject({
      journey: 'student_individual',
      fields: [{
        field: 'studentIndividual.student.email', kind: 'student', email: 'taken@example.test', student: 0,
        firstName: 'Jo', lastName: 'Lee',
      }],
    })
    expect(wrapper.find('.email-check-note--checking').exists()).toBe(false)
    finishCheck()
    await flushPromises()
    const field = () => wrapper.get('#studentIndividual-student-email').element.closest('.registration-field')!
    expect(field().textContent).toContain('An account with this email already exists.')

    await continueStep(wrapper)
    expect(step(wrapper)).toBe(0)

    await leave(wrapper, '#studentIndividual-student-email', 'jo.lee@example.test')
    expect(field().textContent).not.toContain('already exists')
    await continueStep(wrapper)
    expect(step(wrapper)).toBe(1)
  })

  it('needs a warning ticked under the box, or the address changed, to go on', async () => {
    const path = 'students.0.overrides.ConfirmEmailInvalidOverride'
    answers['jo@unsure.test'] = {
      ok: false, severity: 'soft',
      warnings: [{
        code: 'email_invalid', message: "This email address couldn't be verified.",
        field: 'students.0.email', override_field: path,
      }],
    }
    const wrapper = await start()

    await leave(wrapper, '#studentIndividual-student-email', 'jo@unsure.test')
    const note = wrapper.get('.email-check-note__tick')
    expect(note.text()).toBe("This email address couldn't be verified.")
    // Across the whole row, as its box.
    expect(wrapper.get('.email-check-note__ticks').classes()).toContain('student-editor__note')
    await continueStep(wrapper)
    expect(step(wrapper)).toBe(0)
    expect(note.text()).toContain("Tick this box if it's correct, or change the email.")
    expect(note.get('input').attributes('aria-invalid')).toBe('true')

    await note.get('input').setValue(true)
    await continueStep(wrapper)
    expect(step(wrapper)).toBe(1)
    // Back: still ticked. Another address: asked nothing.
    Object.assign(wrapper.vm as unknown as { currentStep: number }, { currentStep: 0 })
    await flushPromises()
    expect((wrapper.get('.email-check-note__tick input').element as HTMLInputElement).checked).toBe(true)
    await leave(wrapper, '#studentIndividual-student-email', 'jo.lee@example.test')
    expect(wrapper.find('.email-check-note__tick').exists()).toBe(false)
  })

  it("checks a box Continue is pressed on without leaving it, and asks again when their name changes", async () => {
    const typo = (override: string, message: string) => ({
      code: 'x', message, field: 'students.0.email', override_field: `students.0.overrides.${override}`,
    })
    // Both of its warnings at once.
    answers['jo.le@example.test'] = {
      ok: false, severity: 'soft',
      warnings: [typo('ConfirmEmailInvalidOverride', 'Not sure of it.'), typo('ConfirmNameEmailOverride', 'It may have a typo.')],
    }
    const wrapper = await start()
    await wrapper.get('#studentIndividual-student-email').setValue('jo.le@example.test')
    await continueStep(wrapper)
    expect(step(wrapper)).toBe(0)
    const ticks = () => wrapper.findAll('.email-check-note__tick input')
    expect(ticks()).toHaveLength(2)
    await ticks()[0]!.setValue(true)
    await continueStep(wrapper)
    expect(step(wrapper)).toBe(0)
    await ticks()[1]!.setValue(true)

    // What was ticked was about the old name.
    await wrapper.get('#studentIndividual-student-firstName').setValue('Joe')
    await continueStep(wrapper)
    expect(step(wrapper)).toBe(0)
    expect(ticks().map((tick) => (tick.element as HTMLInputElement).checked)).toEqual([false, false])
    for (const tick of ticks()) await tick.setValue(true)
    await continueStep(wrapper)
    expect(step(wrapper)).toBe(1)
  })
})

describe("a student's School", () => {
  it('warns about a university as the box leaves, to tick there', async () => {
    const message = 'This looks like a university, not a school. Please confirm if this is correct.'
    answers['University of Sydney'] = {
      ok: false, severity: 'soft',
      warnings: [{
        code: 'university_school', message, field: 'students.0.school',
        override_field: 'students.0.overrides.ConfirmSchoolOverride',
      }],
    }
    const wrapper = mountPage()
    await clickButton(wrapper, 'Student')
    await clickButton(wrapper, "I don't have a group")
    Object.assign(wrapper.vm as unknown as { currentStep: number; maxReachedStep: number }, {
      currentStep: 1, maxReachedStep: 1,
    })
    await flushPromises()

    await leave(wrapper, '#studentIndividual-student-school', 'University of Sydney')

    expect(checks.at(-1)).toMatchObject({
      journey: 'student_individual',
      fields: [{
        field: 'studentIndividual.student.school', kind: 'school', email: '', school: 'University of Sydney',
        student: 0,
      }],
    })
    const note = wrapper.get('.email-check-note__tick')
    expect(note.text()).toBe(message)
    await continueStep(wrapper)
    expect(step(wrapper)).toBe(1)
    expect(note.text()).toContain("Tick this box if it's correct, or change the school.")
    expect(note.text()).not.toContain('Yes, this school is correct')
  })
})

describe('a supervisor registering themselves', () => {
  it('checks their own address as theirs', async () => {
    const wrapper = mountPage()
    await clickButton(wrapper, 'Supervisor')

    await leave(wrapper, '#supervisor-email', 'sam@example.test')

    expect(checks.at(-1)).toMatchObject({
      journey: 'supervisor',
      fields: [{ field: 'supervisor.email', kind: 'supervisor_self', email: 'sam@example.test' }],
    })
  })
})

describe('an address that already has an account', () => {
  const MESSAGE = 'An account with this email already exists.'
  const taken = (signIn: boolean) => ({
    ok: false, severity: 'hard', code: 'email_taken', message: MESSAGE, ...(signIn ? { sign_in: true } : {}),
  })
  const errorOf = (wrapper: VueWrapper, selector: string) =>
    wrapper.get(selector).element.closest('.registration-field')!.querySelector('.registration-field__error')
  const forms: Array<[string, string[], string]> = [
    ['a student on their own', ['Student', "I don't have a group"], '#studentIndividual-student-email'],
    ['a student with a group', ['Student', 'I have a group'], '#studentTeam-creator-email'],
    ['a mentor', ['Mentor'], '#mentor-email'],
    ['a supervisor', ['Supervisor'], '#supervisor-email'],
  ]

  it.each(forms)('offers %s to sign in instead, after the message', async (_who, buttons, selector) => {
    answers['mine@example.test'] = taken(true)
    const wrapper = mountPage()
    for (const button of buttons) await clickButton(wrapper, button)

    await leave(wrapper, selector, 'mine@example.test')

    const error = errorOf(wrapper, selector)!
    expect(error.textContent!.replace(/\s+/g, ' ').trim()).toBe(`${MESSAGE} Sign in instead`)
    expect(error.querySelector('a')).not.toBeNull()

    // Another address: neither.
    await leave(wrapper, selector, 'other@example.test')
    expect(errorOf(wrapper, selector)).toBeNull()
  })

  it.each(forms)('only shows %s the message when it is another kind of account', async (_who, buttons, selector) => {
    answers['theirs@example.test'] = taken(false)
    const wrapper = mountPage()
    for (const button of buttons) await clickButton(wrapper, button)

    await leave(wrapper, selector, 'theirs@example.test')

    const error = errorOf(wrapper, selector)!
    expect(error.textContent!.trim()).toBe(MESSAGE)
    expect(error.querySelector('a')).toBeNull()
  })

  it('offers it too when only Submit finds the account', async () => {
    const wrapper = mountPage()
    await clickButton(wrapper, 'Supervisor')
    // Fine when it's left: the account is made after.
    await leave(wrapper, '#supervisor-email', 'mine@example.test')
    const setup = wrapper.vm as unknown as {
      currentStep: number
      policiesAgreed: boolean
      forms: { supervisor: Record<string, string> }
    }
    Object.assign(setup.forms.supervisor, {
      firstName: 'Sam', lastName: 'Teacher', school: 'Example High', relationship: 'teacher',
      country: 'Australia', state: 'NSW', pronouns: 'He/him',
    })
    setup.currentStep = 2
    setup.policiesAgreed = true
    await flushPromises()
    answers['mine@example.test'] = taken(true)
    refusal = { error: MESSAGE, code: 'invalid', request_id: 'x', fields: { 'supervisor.email': [MESSAGE] } }

    await wrapper.get('form').trigger('submit')
    await vi.waitFor(() => expect(errorOf(wrapper, '#supervisor-email')?.querySelector('a')).not.toBeNull())

    expect(step(wrapper)).toBe(0)
    expect(errorOf(wrapper, '#supervisor-email')!.textContent).toContain(MESSAGE)
  })
})
