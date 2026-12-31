// El instalador cuenta puntos de código. No se recortan espacios ni se modifica la entrada.
export function newPasswordIssue(password: string, confirmation: string) {
  if (!password) return 'required'
  const length = Array.from(password).length
  if (length < 12) return 'passwordTooShort'
  if (length > 256) return 'passwordTooLong'
  if (Array.from(password).some(character => character.charCodeAt(0) < 32)) return 'passwordCharacters'
  return password === confirmation ? null : 'mismatch'
}
