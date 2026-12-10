"use client";

// Last-resort boundary: it replaces the root layout, so no providers, fonts or
// translations are available. Keep it self-contained and bilingual.
export default function GlobalError({ reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return (
    <html lang="en">
      <body
        style={{
          margin: 0,
          minHeight: "100dvh",
          display: "grid",
          placeItems: "center",
          background: "#060a12",
          color: "#e2e8f0",
          fontFamily: "system-ui, sans-serif",
          textAlign: "center",
        }}
      >
        <div role="alert">
          <h1 style={{ fontSize: 18, margin: 0 }}>Chowkidar could not load</h1>
          <p style={{ fontSize: 14, color: "#94a3b8" }}>চৌকিদার লোড করা যায়নি। Please try again.</p>
          <button
            type="button"
            onClick={reset}
            style={{
              marginTop: 12,
              padding: "6px 14px",
              borderRadius: 8,
              border: "1px solid #334155",
              background: "transparent",
              color: "inherit",
              cursor: "pointer",
            }}
          >
            Retry · আবার চেষ্টা করুন
          </button>
        </div>
      </body>
    </html>
  );
}
