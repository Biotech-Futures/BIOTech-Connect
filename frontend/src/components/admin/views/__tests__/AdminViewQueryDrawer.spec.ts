import { describe, it, expect, vi, beforeEach } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import AdminViewQueryDrawer from '../AdminViewQueryDrawer.vue'
import * as adminAPI from '@/utils/adminAPI'
import { appSelectLabels, pickAppSelect } from '@/__tests__/appSelect'

vi.mock('@/utils/adminAPI', async (importOriginal) => {
  const actual = await importOriginal<typeof adminAPI>()
  return {
    ...actual,
    createAdminView: vi.fn(),
    updateAdminView: vi.fn(),
    fetchAdminCountries: vi.fn().mockResolvedValue([
      { id: 1, countryName: 'Australia' },
      { id: 2, countryName: 'Canada' },
    ]),
    fetchAdminStates: vi.fn().mockResolvedValue([
      { id: 1, stateName: 'NSW', countryName: 'Australia' },
      { id: 2, stateName: 'Ontario', countryName: 'Canada' },
    ]),
  }
})

const mountDrawer = (props: Record<string, unknown> = {}) => {
  return mount(AdminViewQueryDrawer, {
    props: {
      modelValue: true,
      view: null,
      ...props,
    },
    global: {
      stubs: {
        FormSheet: {
          props: ['modelValue', 'title', 'description'],
          template: '<div class="form-sheet-stub" v-if="modelValue"><h2>{{ title }}</h2><slot /><slot name="footer" /></div>',
        },
      },
    },
  })
}

describe('AdminViewQueryDrawer.vue', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('renders correctly when open in create mode', async () => {
    const wrapper = mountDrawer()
    await flushPromises()

    expect(wrapper.text()).toContain('Create View')
    expect(wrapper.text()).toContain('View Details')
    expect(wrapper.text()).toContain('Target Roles & Base Filters')
    expect(wrapper.text()).toContain('Advanced Conditions')
    expect(wrapper.text()).toContain('Visible Fields / Columns to Show')
  })

  it('shows error message if submitted with empty name', async () => {
    const wrapper = mountDrawer()
    await flushPromises()

    const nameInput = wrapper.find('#view-name')
    await nameInput.setValue('')

    const form = wrapper.find('form')
    await form.trigger('submit.prevent')
    await flushPromises()

    expect(wrapper.text()).toContain('View Name is required.')
    expect(adminAPI.createAdminView).not.toHaveBeenCalled()
  })

  it('submits create payload when valid', async () => {
    const mockCreatedView: adminAPI.AdminView = {
      id: 99,
      name: 'Test View',
      description: 'Test Description',
      isDefault: false,
      targetRoles: ['student'],
      accountStatus: 'active',
      engagementStatus: 'all',
      advancedConditions: [],
      visibleColumns: ['name', 'email', 'role', 'status'],
    }
    vi.mocked(adminAPI.createAdminView).mockResolvedValueOnce(mockCreatedView)

    const wrapper = mountDrawer()
    await flushPromises()

    await wrapper.find('#view-name').setValue('Test View')
    await wrapper.find('#view-desc').setValue('Test Description')

    const form = wrapper.find('form')
    await form.trigger('submit.prevent')
    await flushPromises()

    expect(adminAPI.createAdminView).toHaveBeenCalledWith(
      expect.objectContaining({
        name: 'Test View',
        description: 'Test Description',
      })
    )
    expect(wrapper.emitted('saved')).toBeTruthy()
    expect(wrapper.emitted('saved')![0][0]).toEqual(mockCreatedView)
  })

  it('populates fields and calls updateAdminView in edit mode', async () => {
    const existingView: adminAPI.AdminView = {
      id: 42,
      name: 'Existing View',
      description: 'Existing Description',
      isDefault: false,
      targetRoles: ['mentor'],
      accountStatus: 'inactive',
      engagementStatus: 'matched',
      advancedConditions: [
        { field: 'country', operator: 'equals', value: 'Australia' },
        { field: 'state', operator: 'equals', value: 'NSW', logic: 'OR' },
      ],
      visibleColumns: ['name', 'email', 'state'],
    }

    const mockUpdatedView = { ...existingView, name: 'Updated View' }
    vi.mocked(adminAPI.updateAdminView).mockResolvedValueOnce(mockUpdatedView)

    const wrapper = mountDrawer({ view: existingView })
    await flushPromises()

    expect(wrapper.text()).toContain('Edit View')
    const connector = wrapper.get('.conditions-builder__logic-pill')
    expect(connector.text()).toBe('AND')
    expect(connector.attributes('disabled')).toBeDefined()
    const nameInput = wrapper.find('#view-name')
    expect((nameInput.element as HTMLInputElement).value).toBe('Existing View')

    await nameInput.setValue('Updated View')
    const form = wrapper.find('form')
    await form.trigger('submit.prevent')
    await flushPromises()

    expect(adminAPI.updateAdminView).toHaveBeenCalledWith(
      42,
      expect.objectContaining({
        name: 'Updated View',
        advancedConditions: [
          { field: 'country', operator: 'equals', value: 'Australia' },
          { field: 'state', operator: 'equals', value: 'NSW', logic: 'AND' },
        ],
      })
    )
    expect(wrapper.emitted('saved')![0][0]).toEqual(mockUpdatedView)
  })

  it('requires a country equality and limits State choices to that country', async () => {
    const wrapper = mountDrawer()
    await flushPromises()
    await wrapper.get('#view-name').setValue('State filter')
    const add = wrapper.get('.conditions-builder__add-rule-btn')
    await add.trigger('click')
    await pickAppSelect(wrapper, '#cond-field-0', 'State')
    expect(wrapper.get('#cond-val-0').attributes('disabled')).toBeDefined()
    expect(wrapper.text()).toContain('Please create a condition selecting a country first')
    await wrapper.get('form').trigger('submit.prevent')
    expect(adminAPI.createAdminView).not.toHaveBeenCalled()

    await add.trigger('click')
    await pickAppSelect(wrapper, '#cond-val-1', 'Australia')
    expect(wrapper.get('.conditions-builder__logic-pill').attributes('disabled')).toBeDefined()
    expect(await appSelectLabels(wrapper, '#cond-val-0')).toEqual(['Select state...', 'NSW'])
    await pickAppSelect(wrapper, '#cond-val-0', 'NSW')

    await pickAppSelect(wrapper, '#cond-val-1', 'Canada')
    expect(wrapper.text()).toContain('Please select a state belonging to the selected country')
    expect(await appSelectLabels(wrapper, '#cond-val-0')).toEqual(['Select state...', 'Ontario'])

    await pickAppSelect(wrapper, '#cond-op-1', 'not equals')
    expect(wrapper.get('#cond-val-0').attributes('disabled')).toBeDefined()
    expect(wrapper.text()).toContain('Please create a condition selecting a country first')
  })
})
