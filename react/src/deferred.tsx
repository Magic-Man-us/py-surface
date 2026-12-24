import { Component, Suspense, type ReactNode } from "react";

type Props = { label: string; children: ReactNode };

/** Keep sibling forms mounted while an optional renderer loads or fails. */
export class Deferred extends Component<Props, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  render() {
    const { label, children } = this.props;
    if (this.state.failed)
      return (
        <span role="alert">
          Could not display {label}. Save your work before reloading.
        </span>
      );
    return (
      <Suspense fallback={<span role="status">Loading {label}…</span>}>
        {children}
      </Suspense>
    );
  }
}
