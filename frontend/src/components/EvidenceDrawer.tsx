import { useEffect, useRef } from 'react'
import type { ReactNode, RefObject } from 'react'
import { Icon } from './Icon'
import './EvidenceDrawer.css'

export function EvidenceDrawer({
  id,
  title,
  context,
  closeLabel,
  onClose,
  children,
  busy = false,
  className = '',
  headingRef,
}: {
  id: string
  title: string
  context: string
  closeLabel: string
  onClose: () => void
  children: ReactNode
  busy?: boolean
  className?: string
  headingRef?: RefObject<HTMLHeadingElement | null>
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const ownHeading = useRef<HTMLHeadingElement>(null)
  const heading = headingRef ?? ownHeading
  useEffect(() => {
    const panel = dialog.current
    panel?.showModal()
    heading.current?.focus()
    return () => panel?.close()
  }, [heading])
  const close = () => {
    // Release the modal's inert background before the caller restores focus.
    dialog.current?.close()
    onClose()
  }
  return (
    <dialog
      ref={dialog}
      id={id}
      className={`evidence-drawer ${className}`}
      aria-labelledby={`${id}-title`}
      aria-busy={busy}
      aria-modal="true"
      onCancel={(event) => {
        event.preventDefault()
        close()
      }}
      onClick={(event) => {
        if (event.target === event.currentTarget) close()
      }}
    >
      <header className="evidence-drawer-heading">
        <div>
          <p>{context}</p>
          <h2 id={`${id}-title`} ref={heading} tabIndex={-1}>
            {title}
          </h2>
        </div>
        <button
          className="evidence-drawer-close"
          onClick={close}
          aria-label={closeLabel}
        >
          <Icon name="close" />
        </button>
      </header>
      <div className="evidence-drawer-body">{children}</div>
    </dialog>
  )
}
