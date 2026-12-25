import React, { Component, ErrorInfo, ReactNode } from "react";

interface Props {
  children?: ReactNode;
}

interface State {
  hasError: boolean;
  error: Error | null;
  errorInfo: ErrorInfo | null;
}

export class ErrorBoundary extends Component<Props, State> {
  public state: State = {
    hasError: false,
    error: null,
    errorInfo: null
  };

  public static getDerivedStateFromError(error: Error): State {
    return { hasError: true, error, errorInfo: null };
  }

  public componentDidCatch(error: Error, errorInfo: ErrorInfo) {
    console.error("Uncaught error:", error, errorInfo);
    this.setState({
      error,
      errorInfo
    });
  }

  public render() {
    if (this.state.hasError) {
      return (
        <div style={{ padding: "40px", fontFamily: "sans-serif", color: "#333" }}>
          <h1 style={{ color: "#e11d48", marginBottom: "20px" }}>🚨 Application Crash</h1>
          <p style={{ fontSize: "16px", marginBottom: "10px" }}>The React application encountered an unhandled runtime error.</p>
          
          <div style={{ background: "#fee2e2", padding: "20px", borderRadius: "8px", border: "1px solid #fca5a5" }}>
            <h3 style={{ margin: "0 0 10px 0", color: "#991b1b" }}>{this.state.error?.name}: {this.state.error?.message}</h3>
            <pre style={{ overflowX: "auto", whiteSpace: "pre-wrap", fontSize: "12px", color: "#7f1d1d" }}>
              {this.state.error?.stack}
            </pre>
          </div>

          {this.state.errorInfo && (
            <div style={{ marginTop: "20px", background: "#f1f5f9", padding: "20px", borderRadius: "8px", border: "1px solid #cbd5e1" }}>
              <h3 style={{ margin: "0 0 10px 0", color: "#334155" }}>Component Stack</h3>
              <pre style={{ overflowX: "auto", whiteSpace: "pre-wrap", fontSize: "12px", color: "#475569" }}>
                {this.state.errorInfo.componentStack}
              </pre>
            </div>
          )}
        </div>
      );
    }

    return this.props.children;
  }
}
