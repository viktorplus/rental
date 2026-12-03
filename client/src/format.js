// Values shared by the screens: the housing types and the price format.

// The values of housing_type in the API (HousingType in apps/listings/choices) and their names on the page.
export const HOUSING_TYPES = [
  ['apartment', 'Квартиры'],
  ['house', 'Дома'],
  ['studio', 'Студии'],
  ['room', 'Комнаты'],
]

const EUR = new Intl.NumberFormat('ru-RU', { style: 'currency', currency: 'EUR', maximumFractionDigits: 0 })

// The API sends a price as a string ("85.00", EUR per night): the page shows "85 €".
export const money = (price) => EUR.format(Number(price))
