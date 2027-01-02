import { references, referenceLabels, sections } from './languages.mjs'

export function onRequest({ locals }) {
  const route = locals.starlightRoute
  const { sidebar, locale = 'es' } = route
  if (route.id === '404') {
    route.head = route.head.filter(({ attrs }) =>
      !attrs?.hreflang && attrs?.rel !== 'canonical' && attrs?.property !== 'og:url')
  }
  sidebar.push({
    type: 'group', label: sections[locale][3], collapsed: true,
    entries: references.map((name, i) => ({
      type: 'link', href: '/docs/reference/' + name + '/?lang=' + locale, label: referenceLabels[i],
      attrs: { hreflang: 'es' }, isCurrent: false,
    })),
  })
}
