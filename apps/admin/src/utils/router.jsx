import { useEffect, useState } from 'react';

const BASE = '/admin';

export function normalizeAdminPath(pathname = window.location.pathname) {
  let path = pathname || '/';
  if (path.length > 1 && path.endsWith('/')) {
    path = path.slice(0, -1);
  }
  if (path === '' || path === '/' || path === BASE) {
    return `${BASE}/overview`;
  }
  if (!path.startsWith(BASE)) {
    return `${BASE}/overview`;
  }
  return path;
}

export function navigate(to, { replace = false } = {}) {
  const target = to.startsWith(BASE) ? to : `${BASE}${to.startsWith('/') ? '' : '/'}${to}`;
  const current = window.location.pathname + window.location.search;
  if (current === target) return;
  if (replace) {
    window.history.replaceState({}, '', target);
  } else {
    window.history.pushState({}, '', target);
  }
  window.dispatchEvent(new PopStateEvent('popstate'));
}

export function useLocation() {
  const [loc, setLoc] = useState(() => ({
    pathname: normalizeAdminPath(window.location.pathname),
    rawPathname: window.location.pathname,
    search: window.location.search,
  }));

  useEffect(() => {
    const onPop = () => {
      setLoc({
        pathname: normalizeAdminPath(window.location.pathname),
        rawPathname: window.location.pathname,
        search: window.location.search,
      });
    };
    window.addEventListener('popstate', onPop);
    return () => window.removeEventListener('popstate', onPop);
  }, []);

  return loc;
}

export function Link({ to, children, className = '', onClick, ...props }) {
  const href = to.startsWith(BASE) ? to : `${BASE}${to.startsWith('/') ? '' : '/'}${to}`;
  const handleClick = (e) => {
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0) return;
    e.preventDefault();
    onClick?.(e);
    navigate(href);
  };
  return (
    <a href={href} onClick={handleClick} className={className} {...props}>
      {children}
    </a>
  );
}
