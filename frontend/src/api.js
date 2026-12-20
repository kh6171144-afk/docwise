export const SIGN_IN_REQUIRED = 'docwise:sign-in-required'

export async function documentFetch(url, options) {
  const response = await fetch(url, options)
  if (response.status === 401) window.dispatchEvent(new Event(SIGN_IN_REQUIRED))
  return response
}
