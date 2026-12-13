export function ErrorBanner({ error, onDismiss }) {
  if (!error) return null;
  return (
    <div className="mb-4 flex items-center justify-between gap-3 px-4 py-2.5 rounded-md bg-rose-50 border border-rose-200 text-xs text-rose-800">
      <span>{error}</span>
      {onDismiss && (
        <button type="button" onClick={onDismiss} className="text-rose-600 hover:text-rose-900 font-medium">
          Dismiss
        </button>
      )}
    </div>
  );
}

export function SuccessBanner({ message, onDismiss }) {
  if (!message) return null;
  return (
    <div className="mb-4 flex items-center justify-between gap-3 px-4 py-2.5 rounded-md bg-emerald-50 border border-emerald-200 text-xs text-emerald-800">
      <span>{message}</span>
      {onDismiss && (
        <button type="button" onClick={onDismiss} className="text-emerald-700 hover:text-emerald-900 font-medium">
          Dismiss
        </button>
      )}
    </div>
  );
}
