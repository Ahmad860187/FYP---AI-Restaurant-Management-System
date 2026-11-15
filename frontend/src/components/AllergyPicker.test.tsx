import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { useState } from 'react'
import { afterEach, expect, test, vi } from 'vitest'
import { allergenLabel } from '../domain/menu'
import { AllergyPicker } from './AllergyPicker'

afterEach(cleanup)

function picker(draft: string, selected: string[] = []) {
  const props = {
    label: 'Hummus & warm pita',
    selected,
    choices: ['Milk', 'Sesame'],
    draft,
    onToggle: vi.fn(),
    onDraftChange: vi.fn(),
    onCommitDraft: vi.fn(),
  }
  render(<AllergyPicker {...props} />)
  return props
}

test('a typed allergy stays in view when the picker is shown again', () => {
  // Leaving the order screen and coming back mounts the picker afresh.
  picker('Kiwi')
  expect(screen.getByRole('button', { name: 'Guest allergy' })).toHaveAttribute(
    'aria-expanded',
    'true',
  )
  expect(screen.getByLabelText('Other allergy')).toHaveValue('Kiwi')
})

test('closing the panel adds the typed allergy; no text means it just closes', () => {
  const typed = picker('Kiwi')
  fireEvent.click(screen.getByRole('button', { name: 'Guest allergy' }))
  expect(typed.onCommitDraft).toHaveBeenCalledOnce()
  cleanup()
  const empty = picker('')
  const toggle = screen.getByRole('button', { name: 'Guest allergy' })
  expect(toggle).toHaveAttribute('aria-expanded', 'false')
  fireEvent.click(toggle)
  expect(toggle).toHaveAttribute('aria-expanded', 'true')
  fireEvent.click(toggle)
  expect(toggle).toHaveAttribute('aria-expanded', 'false')
  expect(empty.onCommitDraft).not.toHaveBeenCalled()
})

test('leaving the field never adds the typed allergy by itself', () => {
  const props = picker('Kiwi')
  fireEvent.blur(screen.getByLabelText('Other allergy'))
  expect(props.onCommitDraft).not.toHaveBeenCalled()
})

/** The picker with real state, as App wires it to the order line. */
function Line({
  initialDraft,
  initialSelected = [],
}: {
  initialDraft: string
  initialSelected?: string[]
}) {
  const [draft, setDraft] = useState(initialDraft)
  const [selected, setSelected] = useState(initialSelected)
  return (
    <AllergyPicker
      label="Hummus & warm pita"
      selected={selected}
      choices={['Milk', 'Sesame']}
      draft={draft}
      onToggle={(allergen) =>
        setSelected((list) =>
          list.includes(allergen)
            ? list.filter((a) => a !== allergen)
            : [...list, allergen],
        )
      }
      onDraftChange={setDraft}
      onCommitDraft={() => {
        if (selected.length >= 14) return
        setSelected((list) => [...list, allergenLabel(draft)])
        setDraft('')
      }}
    />
  )
}

test('back on the screen, clearing the typed allergy to retype it keeps the panel open', () => {
  render(<Line initialDraft="Kiwi" />)
  const field = screen.getByLabelText('Other allergy')
  fireEvent.change(field, { target: { value: '' } })
  expect(screen.getByLabelText('Other allergy')).toBe(field)
  expect(screen.getByRole('button', { name: 'Guest allergy' })).toHaveAttribute(
    'aria-expanded',
    'true',
  )
  fireEvent.change(field, { target: { value: 'Mango' } })
  fireEvent.submit(field)
  // Adding keeps the panel and the field, ready for the next allergy.
  expect(
    screen.getByRole('button', { name: 'Remove Mango allergy' }),
  ).toBeVisible()
  expect(screen.getByLabelText('Other allergy')).toHaveValue('')
})

test('a typed allergy that cannot fit keeps its panel open', () => {
  const full = Array.from({ length: 14 }, (_, i) => 'Allergen ' + i)
  render(<Line initialDraft="Mustard" initialSelected={full} />)
  const toggle = screen.getByRole('button', { name: 'Guest allergy' })
  const field = screen.getByLabelText('Other allergy')
  expect(screen.getByRole('alert')).toHaveTextContent('at most 14 allergies')
  fireEvent.click(toggle)
  expect(toggle).toHaveAttribute('aria-expanded', 'true')
  expect(field).toHaveValue('Mustard')
  // The toggle did not close it, so freeing a place and retyping keeps the field.
  fireEvent.click(
    screen.getByRole('button', { name: 'Remove Allergen 0 allergy' }),
  )
  fireEvent.change(field, { target: { value: '' } })
  expect(screen.getByLabelText('Other allergy')).toBe(field)
  expect(toggle).toHaveAttribute('aria-expanded', 'true')
})

test('the field takes a 30-emoji allergy, which the server counts as 30 characters', () => {
  render(<Line initialDraft="" />)
  fireEvent.click(screen.getByRole('button', { name: 'Guest allergy' }))
  const field = screen.getByLabelText('Other allergy')
  expect(field).not.toHaveAttribute('maxlength')
})

test('an insert that does not fit keeps the typed text and the cursor after it', async () => {
  const typed = 'Peanuts - severe, carries EpiPen; also no sesame'
  render(<Line initialDraft={typed} />)
  const field = screen.getByLabelText<HTMLInputElement>('Other allergy')
  // A paste at the start leaves the cursor right after the pasted text.
  fireEvent.change(field, {
    target: {
      value: 'Shellfish, ' + typed,
      selectionStart: 11,
      selectionEnd: 11,
    },
  })
  expect(field).toHaveValue('Sh' + typed)
  // Set as part of the update, before the browser can handle another key.
  expect(field.selectionStart).toBe(2)
})

test('the cursor tells where an insert ended when its text repeats nearby', () => {
  const typed = 'Peanuts - severe, carries EpiPen; also no sesame'
  render(<Line initialDraft={typed} />)
  const field = screen.getByLabelText<HTMLInputElement>('Other allergy')
  // ' nuts' pasted after 'Peanuts' ends with the same letters as the text before it.
  fireEvent.change(field, {
    target: {
      value: 'Peanuts nuts' + typed.slice(7),
      selectionStart: 12,
      selectionEnd: 12,
    },
  })
  expect(field).toHaveValue('Peanuts n' + typed.slice(7))
  expect(field.selectionStart).toBe(9)
})

test('an edit within the limit leaves the cursor where the waiter put it', async () => {
  render(<Line initialDraft="Peanuts" />)
  const field = screen.getByLabelText<HTMLInputElement>('Other allergy')
  fireEvent.change(field, {
    target: { value: 'Peaxnuts', selectionStart: 4, selectionEnd: 4 },
  })
  await Promise.resolve()
  expect(field).toHaveValue('Peaxnuts')
  expect(field.selectionStart).toBe(4)
})

test('a key refused in a full field leaves the text and puts the cursor back', async () => {
  const full = 'x'.repeat(50)
  render(<Line initialDraft={full} />)
  const field = screen.getByLabelText<HTMLInputElement>('Other allergy')
  fireEvent.change(field, {
    target: {
      value: full.slice(0, 10) + 'Q' + full.slice(10),
      selectionStart: 11,
      selectionEnd: 11,
    },
  })
  await Promise.resolve()
  expect(field).toHaveValue(full)
  expect(field.selectionStart).toBe(10)
})

test('a later re-render never moves the cursor back to an old fitted spot', () => {
  const typed = 'Peanuts - severe, carries EpiPen; also no sesame'
  render(<Line initialDraft={typed} />)
  const field = screen.getByLabelText<HTMLInputElement>('Other allergy')
  fireEvent.change(field, {
    target: {
      value: 'Peanuts nuts' + typed.slice(7),
      selectionStart: 12,
      selectionEnd: 12,
    },
  })
  expect(field.selectionStart).toBe(9)
  // The waiter moves the cursor, then something unrelated re-renders the line.
  field.setSelectionRange(6, 6)
  fireEvent.click(screen.getByRole('button', { name: 'Milk' }))
  expect(field.selectionStart).toBe(6)
})
