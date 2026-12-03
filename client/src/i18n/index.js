// The languages of the page: their dictionaries and the one the visitor has chosen.
import de from './de.js'
import en from './en.js'
import ru from './ru.js'

const STORAGE_KEY = 'language'

export const DICTIONARIES = { ru, en, de }
// The language landlords write their listings in; the other ones are translations.
export const ORIGINAL_LANGUAGE = 'ru'

// The choice saved in the browser, else the first known language of the browser itself, else English.
export function readLanguage() {
  const wanted = [localStorage.getItem(STORAGE_KEY), ...navigator.languages.map((tag) => tag.slice(0, 2))]
  return wanted.find((language) => language in DICTIONARIES) ?? 'en'
}

export const saveLanguage = (language) => localStorage.setItem(STORAGE_KEY, language)
