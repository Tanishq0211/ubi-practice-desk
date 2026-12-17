export type Route = { firm?: string; client?: string; view?: string; doc?: string; page?: string }

export function readRoute(): Route {
  return Object.fromEntries(new URLSearchParams(window.location.hash.slice(1)))
}

export function routeLink(route: Route) {
  return "#" + new URLSearchParams(Object.entries(route).filter(([, value]) => value))
}

export function go(route: Route) {
  window.location.hash = routeLink(route)
}
