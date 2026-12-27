// Upload student details' template: an .xlsx with an example row that's never
// registered, said beside the download and left out when uploaded back.
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import RegistrationPage from '@/views/RegistrationPage.vue'
import {
  CSV_EXAMPLE_NOTE,
  CSV_EXAMPLE_ROWS,
  CSV_HEADERS,
  parseRegistrationCsv,
  registrationCsvTemplate,
} from '@/registration/registration'
import { REGISTRATION_GATEWAY_KEY } from '@/registration/registrationGateway'
import { resetCsrfToken } from '@/utils/csrf'

const exampleLines = CSV_EXAMPLE_ROWS.map((row) =>
  CSV_HEADERS.map((header) => (/[",]/.test(row[header]) ? `"${row[header]}"` : row[header])).join(','),
)
const exampleLine = exampleLines.join('\r\n')
const studentLine =
  ',,Sam,Lee,sam.lee@example.test,Example High,10,Australia,NSW,,Biomedical Innovations,Pat,Lee,pat.lee@example.test'

let posted: Array<{ url: string; body: string }> = []
let templateAnswer: Response | null = null
// What each download saved, by its file name.
let saved: Array<{ name: string; blob: Blob }> = []

beforeEach(() => {
  resetCsrfToken()
  posted = []
  saved = []
  templateAnswer = new Response(new Blob(['xlsx bytes']), { status: 200 })
  vi.stubGlobal('scrollTo', vi.fn())
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    const path = String(url)
    if (path.includes('/services/csrf/')) return new Response(JSON.stringify({ csrfToken: 'csrf' }))
    if (path.includes('/registration/sheet/template/')) {
      posted.push({ url: path, body: String(init?.body) })
      return templateAnswer ?? new Response('{}', { status: 500 })
    }
    return new Response('{}')
  }))
  let lastBlob: Blob | null = null
  Object.assign(URL, {
    createObjectURL: vi.fn((blob: Blob) => {
      lastBlob = blob
      return 'blob:template'
    }),
    revokeObjectURL: vi.fn(),
  })
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
    saved.push({ name: this.download, blob: lastBlob! })
  })
})

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  document.body.innerHTML = ''
})

const mountCsvStep = async () => {
  const wrapper = mount(RegistrationPage, {
    props: { mode: 'supervisor' },
    attachTo: document.body,
    global: {
      plugins: [createPinia()],
      provide: { [REGISTRATION_GATEWAY_KEY as symbol]: { submit: vi.fn() } },
      stubs: { RouterLink: { props: ['to'], template: '<a :href="to"><slot /></a>' } },
    },
  })
  ;(wrapper.vm as unknown as { journey: string }).journey = 'supervisor_csv'
  await flushPromises()
  return wrapper
}

const upload = async (wrapper: VueWrapper, text: string) => {
  const input = wrapper.get('.csv-upload input').element as HTMLInputElement
  const file = new File([text], 'students.csv', { type: 'text/csv' })
  Object.defineProperty(file, 'text', { value: async () => text })
  Object.defineProperty(input, 'files', { value: [file], configurable: true })
  input.dispatchEvent(new Event('change'))
  await flushPromises()
}

const clickDownload = async (wrapper: VueWrapper) => {
  await wrapper.get('.template-download__button').trigger('click')
  await flushPromises()
}

describe('the example row', () => {
  it('is left out when uploaded back, and a file of only it is refused', () => {
    const both = parseRegistrationCsv(`${registrationCsvTemplate()}${exampleLine}\r\n${studentLine}\r\n`)
    expect(both.errors).toEqual([])
    expect(both.examples).toEqual([2, 3, 4])
    expect(both.rows.map((row) => row.values.email)).toEqual(['sam.lee@example.test'])

    const alone = parseRegistrationCsv(`${registrationCsvTemplate()}${exampleLine}\r\n`)
    expect(alone.errors).toEqual(["The file only has the template's example rows. Add a row for each student."])
  })

  it('is said beside the download, and when an upload still has it', async () => {
    const wrapper = await mountCsvStep()
    expect(wrapper.get('[data-test="template-example-note"]').text()).toContain(
      "The template has example rows (a group of two, and a student on their own) to show how to fill it in. They won't be registered",
    )

    await upload(wrapper, `${registrationCsvTemplate()}${exampleLine}\r\n${studentLine}\r\n`)

    expect(wrapper.get('[data-test="template-example-left-out"]').text()).toBe(
      "Rows 2, 3, 4 are the template's examples, so they won't be registered.",
    )
    wrapper.unmount()
  })
})

describe("a spreadsheet's groups on the page", () => {
  type Row = { values: { group: string; group_interests: string; interests: string }; category: string }
  const line = (name: string, group: string, areas: string) =>
    `${group},"${areas}",${name},Lee,${name.toLowerCase()}@example.test,High School,10,Australia,NSW,,Water & Energy Tech,,,`
  const edit = async (wrapper: VueWrapper, row: number) => {
    await wrapper.get(`#csv-edit-${row}`).trigger('click')
    await flushPromises()
  }

  it('are fixed for every row from any of them, and listed on Review', async () => {
    const wrapper = await mountCsvStep()
    const setup = wrapper.vm as unknown as { currentStep: number; forms: { supervisorCsv: { rows: Row[] } } }
    await upload(wrapper, `${registrationCsvTemplate()}${[
      line('Sam', 'Team A', 'Water & Energy Tech'), line('Ana', 'Team A', ''), line('Kai', '', ''),
    ].join('\r\n')}\r\n`)
    setup.currentStep = 1
    await flushPromises()
    const rows = () => setup.forms.supervisorCsv.rows
    expect(wrapper.get('.csv-table').text()).toContain('Team A')
    expect(rows().map((row) => row.category)).toEqual(['invalid', 'invalid', 'review-required'])

    // One change to the group's areas is for everyone in it.
    await edit(wrapper, 3)
    expect(wrapper.find('input[name="csv-row-3-interests"]').exists()).toBe(false)
    await wrapper.get('input[name="csv-row-3-groupInterests"][value="Space & Astrobiology"]').setValue(true)
    expect(rows().slice(0, 2).map((row) => row.values.group_interests)).toEqual(Array(2).fill('Space & Astrobiology'))
    expect(rows().map((row) => row.category)).not.toContain('invalid')

    // Put in the group, a student takes its areas; out of it, they're gone.
    await edit(wrapper, 4)
    await wrapper.get('#csv-row-4-group').setValue('team a')
    expect(rows()[2]!.values).toMatchObject({ group_interests: 'Space & Astrobiology', interests: '' })
    await wrapper.get('#csv-row-4-group').setValue('')
    expect(rows()[2]!.values).toMatchObject({ group_interests: '', interests: 'Water & Energy Tech' })
    expect(wrapper.find('input[name="csv-row-4-interests"]').exists()).toBe(true)

    setup.currentStep = 2
    await flushPromises()
    expect(wrapper.findAll('.review-section h3').map((heading) => heading.text())).toEqual([
      'Group: Team A', 'Students not in a group',
    ])
    expect(wrapper.get('.review-section').text()).toContain('Space & Astrobiology')
    wrapper.unmount()
  })
})

describe('Download example template', () => {
  it('saves an .xlsx with the columns and the example row', async () => {
    const wrapper = await mountCsvStep()

    await clickDownload(wrapper)

    expect(JSON.parse(posted[0]!.body)).toEqual({
      header: [
        'Group', "Group's Area(s) of Interest", 'First Name', 'Last Name', 'Email', 'School', 'Year Level', 'Country',
        'State', 'Gender', 'Area(s) of Interest',
        'Guardian First Name', 'Guardian Last Name', 'Guardian Email',
      ],
      examples: CSV_EXAMPLE_ROWS.map((row) => CSV_HEADERS.map((header) => row[header])),
      note: CSV_EXAMPLE_NOTE,
    })
    expect(saved.map((file) => file.name)).toEqual(['biotech-registration-template.xlsx'])
    wrapper.unmount()
  })

  it("saves the same as a CSV when the server can't make one", async () => {
    templateAnswer = null
    const wrapper = await mountCsvStep()

    await clickDownload(wrapper)

    expect(saved.map((file) => file.name)).toEqual(['biotech-registration-template.csv'])
    const text = await new Promise<string>((resolve) => {
      const reader = new FileReader()
      reader.onload = () => resolve(String(reader.result))
      reader.readAsText(saved[0]!.blob)
    })
    // The note has a comma, so it's quoted.
    expect(text).toBe(
      `${registrationCsvTemplate()}${exampleLines.map((line) => `${line},"${CSV_EXAMPLE_NOTE}"\r\n`).join('')}`,
    )
    // Uploaded back as it is: its examples left out, and nothing else.
    expect(parseRegistrationCsv(text).examples).toEqual([2, 3, 4])
    wrapper.unmount()
  })
})
