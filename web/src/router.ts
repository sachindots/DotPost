// A tiny hash router: "#/approvals" -> "/approvals". Works under any sub-path.
import { useEffect, useState } from 'react';

export type Route = '/' | '/new' | '/approvals' | '/activity' | '/failures' | '/reports' | '/settings';
const ROUTES: Route[] = ['/', '/new', '/approvals', '/activity', '/failures', '/reports', '/settings'];

export function currentRoute(): Route {
  const h = window.location.hash;
  if (!h.startsWith('#/')) return '/';
  const path = h.slice(1).split('?')[0];
  return (ROUTES as string[]).includes(path) ? (path as Route) : '/';
}

export function useRoute(): Route {
  const [route, setRoute] = useState<Route>(currentRoute);
  useEffect(() => {
    const on = () => setRoute(currentRoute());
    window.addEventListener('hashchange', on);
    return () => window.removeEventListener('hashchange', on);
  }, []);
  return route;
}

export function href(route: Route): string {
  return '#' + route;
}

export function navigate(route: Route): void {
  window.location.hash = route;
}
