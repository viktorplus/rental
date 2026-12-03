// Money and dates in the language of the page.

export const HOUSING_TYPES = ['apartment', 'house', 'studio', 'room']

export function formats(language) {
  const euro = new Intl.NumberFormat(language, {
    style: 'currency',
    currency: 'EUR',
    trailingZeroDisplay: 'stripIfInteger',
  })
  const date = new Intl.DateTimeFormat(language, { dateStyle: 'medium', timeZone: 'UTC' })
  return {
    // The API sends a price as a string ("85.00", EUR): the page shows "85 €".
    money: (price) => euro.format(Number(price)),
    // "2026-12-03" or a date with time: the page shows the day.
    day: (value) => date.format(new Date(value.slice(0, 10))),
  }
}

// Today as the API writes dates: "2026-12-03".
export const today = () => new Date().toLocaleDateString('sv')
