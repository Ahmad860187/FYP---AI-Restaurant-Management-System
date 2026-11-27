type IconName =
  | 'menu'
  | 'order'
  | 'kitchen'
  | 'search'
  | 'plus'
  | 'minus'
  | 'arrow'
  | 'close'
  | 'leaf'
  | 'clock'
  | 'bag'
  | 'check'
  | 'chevron'
  | 'ask'
const paths: Record<IconName, string> = {
  menu: 'M4 4h6v6H4z M14 4h6v6h-6z M4 14h6v6H4z M14 14h6v6h-6z',
  order: 'M6 3h12v18l-3-2-3 2-3-2-3 2z M9 7h6 M9 11h6 M9 15h3',
  kitchen:
    'M5 12a4 4 0 0 1-1-7 5 5 0 0 1 8-2 5 5 0 0 1 8 2 4 4 0 0 1-1 7v8H5z M5 16h14',
  search: 'M21 21l-5-5 M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0',
  plus: 'M12 5v14 M5 12h14',
  minus: 'M5 12h14',
  arrow: 'M4 12h16 M14 6l6 6-6 6',
  close: 'M6 6l12 12 M6 18L18 6',
  leaf: 'M20 3c-12-1-18 5-15 12 7 5 16 0 15-12z M4 21L15 9',
  clock: 'M12 7v5l3 2 M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0',
  bag: 'M5 7h14l2 14H3z M8 8V6a4 4 0 0 1 8 0v2',
  check: 'M5 12l4 4L19 6',
  chevron: 'M8 5l7 7-7 7',
  ask: 'M4 5h16v11H10l-5 4v-4H4z M8 9h8 M8 12h5',
}
export function Icon({ name, size = 20 }: { name: IconName; size?: number }) {
  return (
    <svg
      className={'icon icon-' + name}
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d={paths[name]} />
    </svg>
  )
}
