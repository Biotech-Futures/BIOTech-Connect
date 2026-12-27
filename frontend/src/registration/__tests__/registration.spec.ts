import { describe, expect, it } from 'vitest'

import {
  CSV_HEADERS,
  CSV_HEADER_LABELS,
  GUARDIAN_INCOMPLETE,
  GUARDIAN_TOGETHER,
  createPendingPeer,
  createRegistrationForms,
  findCrossRoleEmailConflicts,
  csvGroups,
  parseRegistrationCsv,
  parseRegistrationInterests,
  registrationCsvTemplate,
  revalidateRegistrationCsvRows,
  type CsvHeader,
} from '@/registration/registration'
import { buildRegistrationRequest } from '@/registration/registrationGateway'

const studentCsv = () =>
  `${registrationCsvTemplate()},,Alex,Morgan,alex.morgan@example.edu.au,Example Secondary College,10,Australia,NSW,,"Biomedical Innovations, AI & Robotics and Smart Systems",Taylor,Morgan,taylor.morgan@example.com\r\n`

describe('registration form factories', () => {
  it('does not assign the deferred grouping preference in the form or CSV template', () => {
    expect(createRegistrationForms().supervisorIndividual.groupingPreference).toBe('')
    expect(registrationCsvTemplate()).not.toContain('grouping_preference')
    expect(parseRegistrationCsv(studentCsv()).rows[0].values).not.toHaveProperty('grouping_preference')
  })

  it("leaves out the guardian's relationship, and ignores extra columns and the rows only they fill", () => {
    expect(registrationCsvTemplate()).toBe(
      "Group,Group's Area(s) of Interest,First Name,Last Name,Email,School,Year Level,Country,State,Gender,Area(s) of Interest,Guardian First Name,Guardian Last Name,Guardian Email\r\n",
    )
    const extra = `${CSV_HEADERS.join(',')},guardian_relationship,notes\r\n,,Alex,Morgan,alex@example.edu.au,Example Secondary College,10,Australia,NSW,,Biomedical Innovations,Taylor,Morgan,taylor@example.com,Parent,Keen\r\n,,,,,,,,,,,,,,,Just a note\r\n`
    const result = parseRegistrationCsv(extra)
    expect(result.errors).toEqual([])
    expect(result.rows).toHaveLength(1)
    expect(result.rows[0]!.category).toBe('valid')
    expect(result.rows[0]!.values).not.toHaveProperty('guardian_relationship')
  })

  it('starts every group member as Member 1, with their guardian optional', () => {
    const forms = createRegistrationForms()
    // No country is chosen for anyone: each picks their own.
    expect(forms.studentTeam.creator.country).toBe('')
    expect(forms.mentor.country).toBe('')
    for (const peer of [forms.studentTeam.teammates[0], createPendingPeer()]) {
      expect(peer).toMatchObject({
        school: '',
        yearLevel: '',
        country: '',
        state: '',
        interests: [],
        guardianDeferred: true,
      })
    }
  })
  it('starts group journeys at the required two-student minimum', () => {
    const forms = createRegistrationForms()

    expect(forms.studentTeam.teammates).toHaveLength(1)
    expect(forms.supervisorGroup.students).toHaveLength(2)
  })

  it('builds backend-compatible team, group, and included CSV collections', () => {
    const forms = createRegistrationForms()
    forms.supervisorCsv.rows = parseRegistrationCsv(studentCsv()).rows

    const team = buildRegistrationRequest('student_team', forms).payload as {
      creator: unknown
      teammates: unknown[]
    }
    const group = buildRegistrationRequest('supervisor_group', forms).payload as {
      students: unknown[]
    }
    const csv = buildRegistrationRequest('supervisor_csv', forms).payload as {
      rows: unknown[]
    }

    expect(team.creator).toBeDefined()
    expect(team.teammates).toHaveLength(1)
    expect(group.students).toHaveLength(2)
    expect(csv.rows).toHaveLength(1)
  })
})

describe('parseRegistrationCsv', () => {
  it('downloads an empty template without sample people or grouping choices', () => {
    expect(registrationCsvTemplate()).toBe(
      `${CSV_HEADERS.map((header) => CSV_HEADER_LABELS[header]).join(',')}\r\n`,
    )
    expect(parseRegistrationCsv(registrationCsvTemplate()).errors).toEqual([
      'The CSV has a header row but no student rows.',
    ])
  })

  it('parses quoted comma-separated interests and preserves legacy separators', () => {
    const row = parseRegistrationCsv(studentCsv()).rows[0]
    expect(row.category).toBe('valid')
    expect(parseRegistrationInterests(row.values.interests)).toEqual([
      'Biomedical Innovations',
      'AI & Robotics and Smart Systems',
    ])
    for (const separator of [',', '|', ';']) {
      expect(
        parseRegistrationInterests(` Biomedical Innovations ${separator} Water & Energy Tech `),
      ).toEqual(['Biomedical Innovations', 'Water & Energy Tech'])
    }
  })
  it('revalidates corrected fields without losing row identity or entered spaces', () => {
    const rows = parseRegistrationCsv(studentCsv()).rows
    rows[0].values.email = 'invalid'
    rows[0].values.year_level = '8'
    const invalid = revalidateRegistrationCsvRows(rows)
    expect(invalid[0].category).toBe('invalid')
    expect(invalid[0].fieldErrors).toMatchObject({
      email: 'Student email format is invalid.',
      year_level: 'Year level must be 9, 10, 11, or 12.',
    })
    invalid[0].values.email = 'corrected@example.test'
    invalid[0].values.year_level = '11'
    invalid[0].values.first_name = 'Alex '
    const corrected = revalidateRegistrationCsvRows(invalid)
    expect(corrected[0]).toMatchObject({
      rowNumber: 2,
      category: 'valid',
      issues: [],
      fieldErrors: {},
    })
    expect(corrected[0].values.first_name).toBe('Alex ')
  })

  it('updates every affected duplicate row after editing, excluding and reincluding', () => {
    const row = parseRegistrationCsv(studentCsv()).rows[0]
    const rows = [
      row,
      {
        ...row,
        rowNumber: 3,
        values: { ...row.values, email: ` ${row.values.email.toUpperCase()} ` },
      },
    ]
    const duplicate = revalidateRegistrationCsvRows(rows)
    expect(duplicate.map((entry) => entry.category)).toEqual(['invalid', 'invalid'])
    expect(revalidateRegistrationCsvRows(duplicate, [3])[0].category).toBe('valid')
    expect(revalidateRegistrationCsvRows(duplicate, [3]).map((entry) => entry.rowNumber)).toEqual([
      2, 3,
    ])
    expect(revalidateRegistrationCsvRows(duplicate).map((entry) => entry.category)).toEqual([
      'invalid',
      'invalid',
    ])
    duplicate[1].values.email = 'different@example.test'
    expect(revalidateRegistrationCsvRows(duplicate).map((entry) => entry.category)).toEqual([
      'valid',
      'valid',
    ])
  })

  it('rechecks guardian conflicts and review-only fields after corrections', () => {
    const row = parseRegistrationCsv(studentCsv()).rows[0]
    const peer = { ...row, rowNumber: 3, values: { ...row.values, email: 'peer@example.test' } }
    row.values.guardian_email = peer.values.email
    expect(revalidateRegistrationCsvRows([row, peer])[0].fieldErrors?.guardian_email).toContain(
      'cannot be listed as a guardian',
    )
    expect(revalidateRegistrationCsvRows([row, peer], [3])[0].category).toBe('valid')
    row.values.guardian_email = 'guardian@example.test'
    // Interests are optional, but each one of the options (in any case).
    row.values.interests = 'Unknown interest'
    const unknown = revalidateRegistrationCsvRows([row, peer])[0]
    expect(unknown.category).toBe('invalid')
    expect(unknown.fieldErrors?.interests).toBe('Not an Area(s) of Interest option: Unknown interest.')
    row.values.interests = 'biomedical innovations'
    expect(revalidateRegistrationCsvRows([row, peer])[0].category).toBe('valid')
    row.values.interests = ''
    expect(revalidateRegistrationCsvRows([row, peer])[0].category).toBe('valid')
    // A State in Australia, as on the student form; elsewhere it's optional.
    row.values.state = ''
    expect(revalidateRegistrationCsvRows([row, peer])[0].fieldErrors?.state).toBe(
      'Enter the Australian state or territory.',
    )
    row.values.country = 'New Zealand'
    expect(revalidateRegistrationCsvRows([row, peer])[0].category).toBe('valid')
  })

  it('rejects more than 1000 student rows', () => {
    const [header, example] = studentCsv().trim().split('\n')
    const rows = Array.from({ length: 1001 }, (_, index) =>
      example.replace(/[^,]+@[^,]+/, `student-${index}@example.test`),
    )
    const accepted = parseRegistrationCsv([header, ...rows.slice(0, 1000)].join('\n'))
    expect(accepted.rows).toHaveLength(1000)
    expect(accepted.rows.every((row) => row.category === 'valid')).toBe(true)
    expect(parseRegistrationCsv([header, ...rows].join('\n')).errors).toEqual([
      'Upload no more than 1000 students per CSV.',
    ])
  })
  it('parses quoted values and classifies complete rows as valid', () => {
    const template = studentCsv().replace(
      'Example Secondary College',
      '"Example Secondary College, Sydney"',
    )
    const result = parseRegistrationCsv(template)

    expect(result.errors).toEqual([])
    expect(result.rows).toHaveLength(1)
    expect(result.rows[0].values.school).toBe('Example Secondary College, Sydney')
    expect(result.rows[0].category).toBe('valid')
  })

  it('preserves original line numbers across blank lines and quoted multiline cells', () => {
    const [header, row] = studentCsv().trim().split('\r\n')
    const multiline = row.replace('Example Secondary College', '"Example Secondary\nCollege"')
    const next = row.replace('alex.morgan@example.edu.au', 'second@example.test')
    const result = parseRegistrationCsv(`\r\n${header}\r\n\r\n${multiline}\r\n\r\n${next}\r\n`)
    expect(result.errors).toEqual([])
    expect(result.rows.map((entry) => entry.rowNumber)).toEqual([4, 7])
    expect(result.rows[0].values.school).toBe('Example Secondary\nCollege')
  })

  it('separates review-required and invalid rows', () => {
    const base = Object.fromEntries(CSV_HEADERS.map((header) => [header, ''])) as Record<
      (typeof CSV_HEADERS)[number],
      string
    >
    const review = {
      ...base,
      first_name: 'Sam',
      last_name: 'Lee',
      email: 'sam@example.edu.au',
      school: 'Example School',
      year_level: '11',
      country: 'Australia',
      state: 'NSW',
      interests: 'Space & Astrobiology',
    }
    const invalid = { ...review, email: 'not-an-email', year_level: '8' }
    const encode = (row: typeof review) =>
      CSV_HEADERS.map((header) => {
        const value = row[header]
        return value.includes(',') ? `"${value}"` : value
      }).join(',')
    const result = parseRegistrationCsv(
      `${CSV_HEADERS.join(',')}\n${encode(review)}\n${encode(invalid)}`,
    )

    expect(result.rows.map((row) => row.category)).toEqual(['review-required', 'invalid'])
    expect(result.rows[0].issues[0]).toContain('Guardian details are deferred')
  })

  it("refuses a half-filled guardian on each missing field, as the server does", () => {
    const base = Object.fromEntries(CSV_HEADERS.map((header) => [header, ''])) as Record<
      (typeof CSV_HEADERS)[number],
      string
    >
    const student = {
      ...base,
      first_name: 'Sam',
      last_name: 'Lee',
      email: 'sam@example.edu.au',
      school: 'Example School',
      year_level: '11',
      country: 'Australia',
      state: 'NSW',
    }
    const encode = (row: typeof student) => CSV_HEADERS.map((header) => row[header]).join(',')
    const rows = [
      { ...student, guardian_email: 'parent@example.com' },
      {
        ...student,
        email: 'jo@example.edu.au',
        guardian_first_name: 'Pat',
        guardian_last_name: 'Lee',
        guardian_email: 'parent@example.com',
      },
    ]
    const result = parseRegistrationCsv([CSV_HEADERS.join(','), ...rows.map(encode)].join('\n'))

    const [halfFilled, complete] = result.rows
    expect(halfFilled!.category).toBe('invalid')
    expect(halfFilled!.fieldErrors).toEqual({
      guardian_first_name: GUARDIAN_TOGETHER,
      guardian_last_name: GUARDIAN_TOGETHER,
    })
    // Once, and short, in the table's Status column.
    expect(halfFilled!.issues).toEqual([GUARDIAN_INCOMPLETE])
    expect(complete!.category).toBe('valid')
  })

  it('rejects files that do not use the prescribed headers', () => {
    const result = parseRegistrationCsv('first_name,email\nAlex,alex@example.com')

    expect(result.rows).toEqual([])
    expect(result.errors[0]).toBe('Column 2 must be Last Name, not email.')
    expect(result.errors.at(-1)).toBe('Column 11 must be Guardian Email.')
  })

  it("takes the template's names, or the old ones, in any case", () => {
    const row = ',,Alex,Morgan,alex@example.edu.au,Example Secondary College,10,Australia,NSW,,,,,'
    for (const headers of [
      CSV_HEADERS.map((header) => CSV_HEADER_LABELS[header]),
      [...CSV_HEADERS],
      CSV_HEADERS.map((header) => CSV_HEADER_LABELS[header].toLowerCase()),
    ]) {
      const result = parseRegistrationCsv(`${headers.join(',')}\n${row}`)
      expect(result.errors).toEqual([])
      expect(result.rows[0].values.first_name).toBe('Alex')
    }
  })

  it('needs the headers in their order', () => {
    const swapped = [...CSV_HEADERS]
    ;[swapped[0], swapped[1]] = [swapped[1]!, swapped[0]!]
    const result = parseRegistrationCsv(swapped.join(','))

    expect(result.rows).toEqual([])
    expect(result.errors).toEqual([
      'Column 1 must be Group, not group_interests.',
      "Column 2 must be Group's Area(s) of Interest, not group.",
    ])
  })

  it("takes an older template's columns, with no one in a group", () => {
    const old =
      'First Name,Last Name,Email,School,Year Level,Country,State,Area(s) of Interest,Guardian First Name,Guardian Last Name,Guardian Email'
    const { errors, rows } = parseRegistrationCsv(
      `${old}\r\nAlex,Morgan,alex@example.edu.au,High School,10,Australia,NSW,Water & Energy Tech,Pat,Morgan,pat@example.com\r\n`,
    )
    expect(errors).toEqual([])
    expect(rows[0]).toMatchObject({
      category: 'valid',
      values: { group: '', group_interests: '', gender: '', interests: 'Water & Energy Tech', guardian_email: 'pat@example.com' },
    })
  })
})

describe("a spreadsheet's groups", () => {
  // One row each: its group, its group's areas, then what else is changed.
  const sheet = (...students: [string, string, Partial<Record<CsvHeader, string>>?][]) =>
    parseRegistrationCsv(
      [
        CSV_HEADERS.join(','),
        ...students.map(([group, areas, changes], index) => {
          const row: Record<CsvHeader, string> = {
            group, group_interests: areas, first_name: 'Student', last_name: String.fromCharCode(65 + index),
            email: `student${index}@example.test`, school: 'High School', year_level: '10', country: 'Australia',
            state: 'NSW', gender: '', interests: '', guardian_first_name: 'Pat', guardian_last_name: 'Lee',
            guardian_email: `pat${index}@family.test`, ...changes,
          }
          return CSV_HEADERS.map((header) => `"${row[header]}"`).join(',')
        }),
      ].join('\r\n'),
    ).rows
  const water = 'Water & Energy Tech'
  const space = 'Space & Astrobiology'

  it('are the rows with the same Group, wherever they are and however it is typed', () => {
    const rows = sheet(['Team A', `${water}, ${space}`], ['', '', { interests: water }], [' team  a ', `${space};${water.toLowerCase()}`])
    expect(rows.map((row) => row.category)).toEqual(['valid', 'valid', 'valid'])
    // In the options' order, so the same areas are the same.
    expect(csvGroups(rows)).toEqual([{ label: 'Team A', interests: [space, water], rows: [0, 2] }])
  })

  it('have 2 to 5 students, which excluding one can change', () => {
    const alone = sheet(['Team A', water])
    expect(alone[0]!.fieldErrors!.group).toBe('Team A has 1 student. A group needs 2 to 5.')
    const six = sheet(...Array.from({ length: 6 }, (): [string, string] => ['1', water]))
    expect(new Set(six.map((row) => row.fieldErrors!.group))).toEqual(new Set(['1 has 6 students. A group needs 2 to 5.']))
    const five = revalidateRegistrationCsvRows(six, [six[2]!.rowNumber])
    expect(five.every((row) => row.category === 'valid')).toBe(true)
  })

  it('have one set of areas, and at least one', () => {
    const differ = sheet(['Team A', water], ['Team A', space])
    expect(differ.map((row) => row.fieldErrors!.group_interests)).toEqual(
      Array(2).fill("Everyone in Team A needs the same Group's Area(s) of Interest."),
    )
    // Left blank on one row is different too.
    expect(sheet(['Team A', water], ['Team A', ''])[0]!.category).toBe('invalid')
    expect(sheet(['Team A', ''], ['Team A', ''])[0]!.fieldErrors!.group_interests).toBe(
      "Enter Group's Area(s) of Interest for Team A.",
    )
    expect(sheet(['Team A', 'Knitting'], ['Team A', 'Knitting'])[0]!.fieldErrors!.group_interests).toBe(
      'Not an Area(s) of Interest option: Knitting.',
    )
  })

  it("are new ones only, and their areas are used over a student's own", () => {
    expect(sheet(['BTF07', water], ['btf07', water])[0]!.fieldErrors!.group).toContain('looks like an existing group')
    expect(sheet(['', water])[0]!.fieldErrors!.group).toBe('Enter a group, or use Area(s) of Interest for a student on their own.')
    // Their own are blanked, even ones that aren't options; not on their own.
    const rows = sheet(['Team A', water, { interests: space }], ['Team A', water, { interests: 'Knitting' }], ['', '', { interests: space }])
    expect(rows.map((row) => [row.category, row.values.interests])).toEqual([['valid', ''], ['valid', ''], ['valid', space]])
  })

  it('take a gender as it is typed, and say when it is their own term', () => {
    const genders = ['', 'female', 'M', 'Non binary', 'prefer not to say', 'Agender', 'They use a different term (please specify)']
    const rows = sheet(...genders.map((gender): [string, string, { gender: string }] => ['', '', { gender }]))
    expect(rows.map((row) => row.category)).toEqual([
      'valid', 'valid', 'valid', 'valid', 'valid', 'review-required', 'invalid',
    ])
    expect(rows[5]!.issues).toEqual(['Gender will be saved as “Agender”, in their own words.'])
    expect(rows[6]!.fieldErrors!.gender).toBe('Enter the term they use.')
  })
})

describe('registration payload and email rules', () => {
  it('checks optional member guardians against every student without checking hidden contacts', () => {
    const forms = createRegistrationForms()
    forms.studentTeam.creator.email = 'creator@example.test'
    const peer = forms.studentTeam.teammates[0]
    peer.email = 'peer@example.test'
    peer.guardian.email = 'creator@example.test'
    expect(findCrossRoleEmailConflicts('student_team', forms)).toEqual([])
    peer.guardianDeferred = false
    expect(findCrossRoleEmailConflicts('student_team', forms)[0]).toContain('member 2 guardian')
  })
  it('blocks a student address reused by an adult role', () => {
    const forms = createRegistrationForms()
    forms.studentIndividual.student.email = 'student@example.com'
    forms.studentIndividual.supervisor.email = 'STUDENT@example.com'

    expect(findCrossRoleEmailConflicts('student_individual', forms)).toEqual([
      'Student email must be different from the supervisor email.',
    ])
  })

  it('normalizes emails without confirmation fields', () => {
    const forms = createRegistrationForms()
    forms.studentIndividual.student.email = ' Student@Example.com '
    forms.studentIndividual.student.emailConfirm = 'Student@Example.com'

    const request = buildRegistrationRequest('student_individual', forms)
    const payload = request.payload as { student: { email: string; emailConfirm?: string } }

    expect(payload.student.email).toBe('student@example.com')
    expect(payload.student.emailConfirm).toBeUndefined()
  })

  it('removes client-only payload values through the shared sanitizer', () => {
    const forms = createRegistrationForms()
    forms.studentIndividual.student.email = ' Student@Example.com '
    forms.studentIndividual.student.emailConfirm = ' Student@Example.com '
    Object.assign(forms.studentIndividual.student, {
      file: new File(['photo'], 'profile.png', { type: 'image/png' }),
      previewUrl: 'blob:preview',
    })

    const gatewayRequest = buildRegistrationRequest('student_individual', forms)

    expect(JSON.stringify(gatewayRequest)).not.toContain('emailConfirm')
    expect(JSON.stringify(gatewayRequest)).not.toContain('previewUrl')
    expect(JSON.stringify(gatewayRequest)).not.toContain('"file"')
  })

  it('excludes explicitly removed invalid CSV rows from the request', () => {
    const forms = createRegistrationForms()
    const parsed = parseRegistrationCsv(studentCsv())
    forms.supervisorCsv.rows = parsed.rows
    forms.supervisorCsv.excludedRowNumbers = [2]

    const request = buildRegistrationRequest('supervisor_csv', forms)
    expect((request.payload as { rows: unknown[] }).rows).toEqual([])
  })

  it('wraps mentor submissions in a backend-discoverable object', () => {
    const forms = createRegistrationForms()
    forms.mentor.email = ' Mentor@Example.com '

    const mentorRequest = buildRegistrationRequest('mentor', forms)

    expect((mentorRequest.payload as { mentor: { email: string } }).mentor.email).toBe(
      'mentor@example.com',
    )
  })
})
