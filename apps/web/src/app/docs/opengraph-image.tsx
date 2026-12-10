import { ImageResponse } from "next/og";

export const alt = "Chowkidar docs: compliance risk intelligence for export supply chains";
export const size = { width: 1200, height: 630 };
export const contentType = "image/png";

const STAGES = ["ingest", "triage", "extract", "map", "score", "remediate", "verify", "repair", "persist"];

export default function Image() {
  return new ImageResponse(
    (
      <div
        style={{
          width: "100%",
          height: "100%",
          display: "flex",
          flexDirection: "column",
          justifyContent: "space-between",
          padding: "64px 72px",
          background: "linear-gradient(135deg, #060a12 0%, #0a1626 60%, #08202a 100%)",
          color: "#e6edf7",
          fontFamily: "sans-serif",
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 18 }}>
          <div
            style={{
              width: 56,
              height: 56,
              borderRadius: 16,
              border: "2px solid rgba(45,212,191,0.5)",
              background: "rgba(45,212,191,0.12)",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              color: "#2dd4bf",
              fontSize: 30,
              fontWeight: 700,
            }}
          >
            C
          </div>
          <div style={{ display: "flex", fontSize: 30, fontWeight: 600 }}>Chowkidar · Docs</div>
        </div>
        <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
          <div style={{ display: "flex", fontSize: 68, fontWeight: 700, color: "#ffffff", lineHeight: 1.05 }}>
            See the risk. Approve the fix.
          </div>
          <div style={{ display: "flex", fontSize: 28, color: "#8da0bb", maxWidth: 980 }}>
            Compliance risk intelligence for Bangladeshi garment exporters facing UFLPA, EU CSDDD and
            forced-labour rules. Live system status, architecture and honest boundaries.
          </div>
        </div>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 10 }}>
          {STAGES.map((stage) => (
            <div
              key={stage}
              style={{
                display: "flex",
                padding: "8px 14px",
                borderRadius: 10,
                border: "1px solid #1b2a42",
                background: "rgba(255,255,255,0.03)",
                color: "#99f6e4",
                fontSize: 20,
              }}
            >
              {stage}
            </div>
          ))}
          <div style={{ display: "flex", marginLeft: "auto", color: "#60728c", fontSize: 20, alignSelf: "center" }}>
            JU_StackMind · not legal advice
          </div>
        </div>
      </div>
    ),
    size,
  );
}
