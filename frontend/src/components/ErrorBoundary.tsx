import { Component, type ErrorInfo, type ReactNode } from "react";

interface Props { children: ReactNode; resetKey: string }
interface State { error: Error | null }

/** Keeps the sidebar and header alive when one view cannot render its data. */
export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error("view crashed", error, info.componentStack);
  }

  componentDidUpdate(prev: Props): void {
    if (prev.resetKey !== this.props.resetKey && this.state.error) this.setState({ error: null });
  }

  render(): ReactNode {
    if (!this.state.error) return this.props.children;
    return (
      <div role="alert" className="rounded-lg border border-crimson/50 bg-surface p-4 text-sm">
        <p className="font-semibold text-[#f87171]">This view could not display the data it received.</p>
        <p className="mt-1 text-muted">
          The response did not have the expected shape. Nothing was changed. Technical detail:{" "}
          <code className="font-mono">{this.state.error.message}</code>
        </p>
        <button type="button" className="mt-3 rounded border border-border px-3 py-1 hover:bg-raised"
          onClick={() => this.setState({ error: null })}>Try again</button>
      </div>
    );
  }
}
