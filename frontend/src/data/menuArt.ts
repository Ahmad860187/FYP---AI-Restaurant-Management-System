// Illustrations are decorative hints for the synthetic seed, not menu data.
export const menuArt: Record<string, { art: ArtKind; accent: string }> = {
  'Hummus & warm pita': { art: 'hummus', accent: 'sand' },
  'Garden fattoush': { art: 'salad', accent: 'sage' },
  'Grilled halloumi': { art: 'halloumi', accent: 'peach' },
  'Lemon herb chicken': { art: 'chicken', accent: 'olive' },
  'Za’atar fries': { art: 'fries', accent: 'butter' },
  'Mint lemonade': { art: 'lemonade', accent: 'mint' },
  'Iced oat latte': { art: 'coffee', accent: 'latte' },
  'Pistachio cloud': { art: 'cake', accent: 'rose' },
}

export type ArtKind =
  | 'hummus'
  | 'salad'
  | 'halloumi'
  | 'chicken'
  | 'fries'
  | 'lemonade'
  | 'coffee'
  | 'cake'
