import { Component, type ErrorInfo, type ReactNode } from "react";

/** Shows a readable message instead of a blank page if a render error ever escapes a page. */
export class ErrorBoundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("UI error", error, info.componentStack);
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className="mx-auto mt-24 max-w-md rounded-lg border border-line bg-surface p-6 text-sm shadow-sm">
        <h1 className="text-base font-semibold">Something went wrong on this page</h1>
        <p className="mt-2 text-muted">Your data is safe. Reload the page to continue.</p>
        <pre className="mt-3 overflow-auto rounded bg-stone-50 p-2 text-xs text-muted">{this.state.error.message}</pre>
        <button className="mt-4 rounded-md bg-brand px-3 py-1.5 font-medium text-on-brand" onClick={() => location.reload()}>Reload</button>
      </div>
    );
  }
}
