/** Suspense fallback for a page inside the operator frame (the layout draws the header). */
export function OperatorLoading({ label }: { label: string }) {
  return (
    <p className="text-fg-muted" role="status" aria-busy="true">
      {label}
    </p>
  );
}
