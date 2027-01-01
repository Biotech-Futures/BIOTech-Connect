/**
 * Each email box on the registration page, checked as it's left and as its
 * step's Continue is pressed: what Submit would refuse (a hard problem, shown
 * as the box's error, which keeps its step from going on) or warn about (soft,
 * shown under it with a tick to confirm, which its step needs to go on: Submit
 * takes the tick, so it isn't asked for again). POST
 * registration/email-check/field/ (email_field_check on the
 * backend): the address's format, the template's placeholder, whether its
 * mailbox exists, whether it's already used, a name that looks like a typo of
 * it, and a guardian or supervisor the same as the student. A student's
 * School box too: a warning when it looks like a university.
 *
 * A check that can't be done (no network, too many in a minute, a gateway
 * without it) says nothing: Submit still checks. It goes through the page's
 * registration gateway (checkEmailField), as Submit does.
 */
import { reactive } from 'vue'

/** student, guardian, supervisor (the one a student names), mentor,
 *  supervisor_self (a supervisor registering themselves), or school (a
 *  student's School box, not an email). */
export type EmailCheckKind = 'student' | 'guardian' | 'supervisor' | 'mentor' | 'supervisor_self' | 'school'

/** A student editor's checked boxes, by their fields under the student. */
export type StudentBoxField = 'email' | 'guardian.email' | 'school'

/** A box: ``field`` is the page's own path for it (its error's), ``student``
 *  the student's place in the registration as Submit sends it. */
export interface EmailBox {
  field: string
  kind: EmailCheckKind
  email: string
  student?: number
  studentEmail?: string
  firstName?: string
  lastName?: string
  /** A school box's school (its ``email`` is empty). */
  school?: string
}

type Result =
  | { ok: true }
  | { ok: false; severity: 'hard'; code: string; message: string; sign_in?: boolean }
  | {
      ok: false
      severity: 'soft'
      warnings: Array<{ code: string; message: string; field: string; override_field: string }>
    }

/** Something to correct, or to tick if it's right. */
export interface EmailBoxWarning {
  /** Which of Submit's confirmations it is ("ConfirmSchoolOverride"). */
  override: string
  message: string
  confirmed: boolean
}

export interface EmailBoxState {
  /** The address (or school) it's about, as it was left. */
  email: string
  status: 'checking' | 'ok' | 'hard' | 'soft'
  message: string
  /** A soft one's warnings, each to tick (``confirm``). */
  warnings?: EmailBoxWarning[]
  confirm?: (override: string, confirmed: boolean) => void
  /** Continue was pressed with one not ticked: it says so. */
  reviewed?: boolean
  /** Its address already has an account of the same kind (a student's on a
   *  student's form, and so on), to sign in to instead (EmailBoxError). */
  signIn?: boolean
}

/** The gateway's check (RegistrationGateway.checkEmailField): the results by
 *  box, or null when it can't be done. */
export type EmailCheckRequest = (body: { journey?: string; fields: unknown[] }) => Promise<Record<string, unknown> | null>

// What a box is checked for: its address, or a school box's school.
const boxValue = (box: EmailBox) => (box.kind === 'school' ? (box.school ?? '') : box.email).trim()

/** The page's boxes, by their paths. */
export function useEmailFieldChecks(options: {
  request: EmailCheckRequest
  journey: () => string | null
}) {
  const boxes = reactive<Record<string, EmailBoxState>>({})
  const pending = new Set<Promise<void>>()
  // What each box was last checked with, so leaving it unchanged asks nothing.
  const asked: Record<string, string> = {}
  // What's been ticked, by what it was about, not where: a group's member
  // removed moves the others up a place, and each keeps their ticks.
  const ticked = new Set<string>()
  const tickOf = (box: EmailBox, override: string) =>
    JSON.stringify([box.kind, boxValue(box).toLowerCase(), box.firstName ?? '', box.lastName ?? '', override])

  const warn = (box: EmailBox, found: Array<Pick<EmailBoxWarning, 'override' | 'message'>>) => {
    boxes[box.field] = {
      email: boxValue(box),
      status: 'soft',
      message: found.map(({ message }) => message).join(' '),
      warnings: found.map(({ override, message }) => ({
        override, message, confirmed: ticked.has(tickOf(box, override)),
      })),
      confirm: (override, confirmed) => {
        if (confirmed) ticked.add(tickOf(box, override))
        else ticked.delete(tickOf(box, override))
        const warning = boxes[box.field]?.warnings?.find((item) => item.override === override)
        if (warning) warning.confirmed = confirmed
      },
    }
  }

  const run = async (box: EmailBox) => {
    const email = boxValue(box)
    boxes[box.field] = { email, status: 'checking', message: '' }
    const journey = options.journey()
    const results = await options
      .request({
        ...(journey ? { journey } : {}),
        fields: [{ ...box, ...(box.kind === 'school' ? { school: email } : { email }) }],
      })
      .catch(() => null)
    const result = (results?.[box.field] ?? null) as Result | null
    // Changed while it was checked: the newer check says.
    if (boxes[box.field]?.email !== email) return
    if (!result) {
      delete boxes[box.field]
    } else if (result.ok) {
      boxes[box.field] = { email, status: 'ok', message: '' }
    } else if (result.severity === 'hard') {
      boxes[box.field] = {
        email, status: 'hard', message: result.message, ...(result.sign_in ? { signIn: true } : {}),
      }
    } else {
      warn(box, result.warnings.map(({ override_field, message }) => ({
        override: override_field.split('.').pop() ?? '', message,
      })))
    }
  }

  /** Left: checked again when anything it's checked with changed. */
  const check = (box: EmailBox) => {
    const email = boxValue(box)
    const before = boxes[box.field]
    if (!email) {
      delete boxes[box.field]
      delete asked[box.field]
      return Promise.resolve()
    }
    const signature = JSON.stringify(box)
    if (asked[box.field] === signature && before && before.email === email) return Promise.resolve()
    asked[box.field] = signature
    const job = run(box).finally(() => pending.delete(job))
    pending.add(job)
    return job
  }

  /** Checked again though nothing in it changed: once Submit refused it. */
  const recheck = (box: EmailBox) => {
    delete asked[box.field]
    return check(box)
  }

  /** A box's state, while it's about the address there now. */
  const stateOf = (field: string, email: string) => {
    const state = boxes[field]
    return state && state.email === email.trim() ? state : undefined
  }

  /** The hard problems, by the boxes' paths, while their address is there. */
  const hardProblems = (current: (field: string) => string) =>
    Object.fromEntries(
      Object.entries(boxes)
        .filter(([field, state]) => state.status === 'hard' && state.email === current(field).trim())
        .map(([field, state]) => [field, state.message]),
    )

  // Its warnings, while they're about what's in the box now.
  const warningsOf = (box: EmailBox) => stateOf(box.field, boxValue(box))?.warnings ?? []

  /** Whether a box has a warning that isn't ticked. */
  const unticked = (box: EmailBox) => warningsOf(box).some(({ confirmed }) => !confirmed)

  /** The warnings ticked in a box, as Submit's confirmations. */
  const confirmations = (box: EmailBox) =>
    warningsOf(box).filter(({ confirmed }) => confirmed).map(({ override }) => override)

  /** Continue was pressed with these boxes' warnings not ticked (none: cleared). */
  const review = (fields: string[]) => {
    for (const [field, state] of Object.entries(boxes)) state.reviewed = fields.includes(field)
  }

  /** Submit's own warnings about a box (its check couldn't be done, say): to
   *  tick there, with any it has already. */
  const refused = (box: EmailBox, found: Array<Pick<EmailBoxWarning, 'override' | 'message'>>) => {
    for (const { override } of found) ticked.delete(tickOf(box, override))
    const others = warningsOf(box).filter(({ override }) => !found.some((warning) => warning.override === override))
    asked[box.field] = JSON.stringify(box)
    warn(box, [...others, ...found])
  }

  /** Whether any check is under way. */
  const checking = () => pending.size > 0

  /** Every check under way, done: before a step goes on. */
  const settled = () => Promise.allSettled([...pending]).then(() => undefined)

  const reset = () => {
    Object.keys(boxes).forEach((key) => delete boxes[key])
    Object.keys(asked).forEach((key) => delete asked[key])
    ticked.clear()
  }

  return {
    boxes, check, recheck, stateOf, hardProblems, unticked, confirmations, review, refused, checking, settled, reset,
  }
}
