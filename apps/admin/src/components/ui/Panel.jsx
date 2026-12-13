export function Panel({ title, subtitle, actions, children, className = '', bodyClassName = 'p-5' }) {
  return (
    <section className={`bg-white border border-[#E2E8F0] rounded-lg ${className}`}>
      {(title || subtitle || actions) && (
        <header className="flex flex-wrap items-center justify-between gap-3 px-5 py-3.5 border-b border-[#E2E8F0]">
          <div className="min-w-0">
            {title && <h2 className="text-sm font-semibold text-[#0F172A] truncate">{title}</h2>}
            {subtitle && <p className="text-xs text-slate-500 mt-0.5 truncate">{subtitle}</p>}
          </div>
          {actions && <div className="flex items-center gap-2 shrink-0">{actions}</div>}
        </header>
      )}
      <div className={bodyClassName}>{children}</div>
    </section>
  );
}
