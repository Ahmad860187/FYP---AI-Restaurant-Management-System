/** LBP per USD as sent by the API ("89500"), grouped for reading, never via floats. */
export function formatRate(rate: string, language = 'en'): string {
  const [whole, fraction] = rate.split('.')
  const grouped = new Intl.NumberFormat(language).format(BigInt(whole))
  return fraction ? `${grouped}.${fraction}` : grouped
}
