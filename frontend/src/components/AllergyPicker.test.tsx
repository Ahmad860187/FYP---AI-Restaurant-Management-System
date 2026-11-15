import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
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
