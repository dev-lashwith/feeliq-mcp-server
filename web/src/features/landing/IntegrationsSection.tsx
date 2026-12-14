import React from "react";

/**
 * Band 6: MCP Integrations grid showing supported AI clients and institutional tools.
 */
export function IntegrationsSection() {
  return (
    <div className="fq-band-container">
      <section
        aria-labelledby="integrations-title"
        className="grid grid-cols-1 items-center gap-10 overflow-hidden rounded-[24px] border border-border bg-surface px-6 py-9 lg:grid-cols-[1.1fr_0.9fr] lg:px-14 lg:py-[52px]"
      >
        <div>
          <h2
            id="integrations-title"
            className="flex flex-wrap items-center gap-3.5 text-[clamp(28px,3.2vw,40px)] font-bold leading-[1.15] tracking-[-0.025em] text-ink"
          >
            <span className="inline-flex h-[52px] items-center gap-2.5 rounded-2xl border border-border bg-white pl-2.5 pr-[18px]">
              <img
                src="/assets/feeliq-emblem.png"
                alt=""
                className="h-[30px] w-[30px] object-contain"
                aria-hidden="true"
              />
              <span>MCP</span>
            </span>
            <span>closes the loop across college tools.</span>
          </h2>
          <p className="mt-[18px] max-w-[540px] text-[16.5px] leading-[1.6] text-[var(--fq-landing-ink-muted)]">
            Query your college timetable inside Claude Desktop, Cursor, Slack,
            WhatsApp bots, or your campus ERP portal. Standard Model Context
            Protocol endpoints built by FeelIQ Technologies mean zero custom
            glue code.
          </p>
        </div>

        <div
          className="grid grid-cols-2 gap-3.5 sm:grid-cols-4"
          aria-label="Supported MCP Clients and Formats"
        >
          {/* Claude MCP */}
          <div className="flex flex-col items-center justify-center gap-2 rounded-[18px] border border-border bg-white px-2.5 py-[18px] text-[12px] font-semibold text-ink shadow-[0_4px_12px_rgba(6,6,6,0.04)] transition-all duration-300 hover:-translate-y-[3px] hover:border-brand">
            <span
              className="grid h-9 w-9 place-items-center rounded-[10px] bg-[#fff4ee]"
              aria-hidden="true"
            >
              <svg width="24" height="24" viewBox="0 0 24 24" fill="none">
                <path
                  d="M12 2.2l1.25 6.45 4.35-4.95-2.1 6.2 6.2-2.1-4.95 4.35L23.2 12l-6.45 1.25 4.95 4.35-6.2-2.1 2.1 6.2-4.35-4.95L12 21.8l-1.25-6.45-4.35 4.95 2.1-6.2-6.2 2.1 4.95-4.35L.8 12l6.45-1.25-4.95-4.35 6.2 2.1-2.1-6.2 4.35 4.95L12 2.2z"
                  fill="#D97757"
                />
              </svg>
            </span>
            <span>Claude MCP</span>
          </div>

          {/* Cursor IDE */}
          <div className="flex flex-col items-center justify-center gap-2 rounded-[18px] border border-border bg-white px-2.5 py-[18px] text-[12px] font-semibold text-ink shadow-[0_4px_12px_rgba(6,6,6,0.04)] transition-all duration-300 hover:-translate-y-[3px] hover:border-brand">
            <span
              className="grid h-9 w-9 place-items-center rounded-[10px] bg-[#f4f4f5]"
              aria-hidden="true"
            >
              <svg width="24" height="24" viewBox="0 0 24 24" fill="none">
                <path
                  d="M12 2L20.66 7V17L12 22L3.34 17V7L12 2Z"
                  fill="#18181B"
                />
                <path
                  d="M12 2L20.66 7L12 12L3.34 7L12 2Z"
                  fill="#52525B"
                />
                <path
                  d="M12 12L20.66 7V17L12 22V12Z"
                  fill="#27272A"
                />
                <path
                  d="M12 12L3.34 7V17L12 22V12Z"
                  fill="#09090B"
                />
                <path
                  d="M12 4.8L18.2 8.4L12 19.2L9.4 13.4L12 12V4.8Z"
                  fill="#FFFFFF"
                />
              </svg>
            </span>
            <span>Cursor IDE</span>
          </div>

          {/* Sheets Sync */}
          <div className="flex flex-col items-center justify-center gap-2 rounded-[18px] border border-border bg-white px-2.5 py-[18px] text-[12px] font-semibold text-ink shadow-[0_4px_12px_rgba(6,6,6,0.04)] transition-all duration-300 hover:-translate-y-[3px] hover:border-brand">
            <span
              className="grid h-9 w-9 place-items-center rounded-[10px] bg-[#eafaf1]"
              aria-hidden="true"
            >
              <svg width="24" height="24" viewBox="0 0 24 24" fill="none">
                <path
                  d="M14 2H6C4.9 2 4 2.9 4 4V20C4 21.1 4.9 22 6 22H18C19.1 22 20 21.1 20 20V8L14 2Z"
                  fill="#0F9D58"
                />
                <path d="M14 2V8H20L14 2Z" fill="#87CEAC" />
                <path
                  d="M7.5 11.5H16.5V18H7.5V11.5Z"
                  stroke="#FFFFFF"
                  strokeWidth="1.3"
                />
                <path
                  d="M7.5 14.75H16.5M12 11.5V18"
                  stroke="#FFFFFF"
                  strokeWidth="1.3"
                />
              </svg>
            </span>
            <span>Sheets Sync</span>
          </div>

          {/* Slack Bot */}
          <div className="flex flex-col items-center justify-center gap-2 rounded-[18px] border border-border bg-white px-2.5 py-[18px] text-[12px] font-semibold text-ink shadow-[0_4px_12px_rgba(6,6,6,0.04)] transition-all duration-300 hover:-translate-y-[3px] hover:border-brand">
            <span
              className="grid h-9 w-9 place-items-center rounded-[10px] bg-[#f8f3f8]"
              aria-hidden="true"
            >
              <svg width="22" height="22" viewBox="0 0 24 24" fill="none">
                <path
                  d="M5.042 15.165a2.528 2.528 0 0 1-2.522 2.523A2.528 2.528 0 0 1 0 15.165a2.527 2.527 0 0 1 2.52-2.52h2.522v2.52zm1.265 0a2.527 2.527 0 0 1 2.521-2.52 2.527 2.527 0 0 1 2.521 2.52v6.313A2.528 2.528 0 0 1 8.828 24a2.528 2.528 0 0 1-2.521-2.522v-6.313z"
                  fill="#E01E5A"
                />
                <path
                  d="M8.828 6.335A2.528 2.528 0 0 1 6.307 3.81 2.528 2.528 0 0 1 8.828 1.29a2.527 2.527 0 0 1 2.521 2.52v2.525H8.828zm0 1.265a2.527 2.527 0 0 1 2.521 2.521v2.521H8.828a2.527 2.527 0 0 1-2.521-2.521V7.6a2.527 2.527 0 0 1 2.521-2.521z"
                  fill="#36C5F0"
                />
                <path
                  d="M18.96 8.828a2.527 2.527 0 0 1 2.522-2.521A2.528 2.528 0 0 1 24 8.828a2.527 2.527 0 0 1-2.521 2.521H18.96V8.828zm-1.265 0a2.527 2.527 0 0 1-2.521 2.521 2.527 2.527 0 0 1-2.521-2.521V2.528A2.527 2.527 0 0 1 15.174 0a2.528 2.528 0 0 1 2.521 2.521v6.307z"
                  fill="#2EB67D"
                />
                <path
                  d="M15.174 18.96a2.528 2.528 0 0 1 2.521 2.522A2.528 2.528 0 0 1 15.174 24a2.527 2.527 0 0 1-2.521-2.52v-2.52h2.521zm0-1.265a2.527 2.527 0 0 1-2.521-2.521v-2.521h2.521a2.527 2.527 0 0 1 2.521 2.521v2.521h-2.521z"
                  fill="#ECB22E"
                />
              </svg>
            </span>
            <span>Slack Bot</span>
          </div>

          {/* WhatsApp */}
          <div className="flex flex-col items-center justify-center gap-2 rounded-[18px] border border-border bg-white px-2.5 py-[18px] text-[12px] font-semibold text-ink shadow-[0_4px_12px_rgba(6,6,6,0.04)] transition-all duration-300 hover:-translate-y-[3px] hover:border-brand">
            <span
              className="grid h-9 w-9 place-items-center rounded-[10px] bg-[#e8fbef]"
              aria-hidden="true"
            >
              <svg width="24" height="24" viewBox="0 0 24 24" fill="none">
                <path
                  d="M12.03 2C6.5 2 2 6.48 2 12.01c0 1.77.46 3.5 1.34 5.02L2 22l5.1-1.33A10 10 0 0 0 12.03 22C17.55 22 22 17.52 22 12S17.55 2 12.03 2Z"
                  fill="#25D366"
                />
                <path
                  d="M17.47 14.95c-.3-.15-1.76-.87-2.03-.97-.27-.1-.47-.15-.67.15-.2.3-.77.97-.94 1.17-.17.2-.35.22-.65.07-.3-.15-1.26-.46-2.4-1.48-.89-.79-1.49-1.77-1.66-2.07-.17-.3-.02-.46.13-.61.13-.13.3-.35.45-.52.15-.17.2-.3.3-.5.1-.2.05-.37-.02-.52-.07-.15-.67-1.61-.92-2.21-.24-.58-.49-.5-.67-.51h-.57c-.2 0-.52.07-.79.37-.27.3-1.04 1.02-1.04 2.48s1.07 2.88 1.22 3.08c.15.2 2.1 3.21 5.09 4.5.71.31 1.27.49 1.7.63.72.23 1.37.2 1.88.12.57-.09 1.76-.72 2.01-1.41.25-.7.25-1.29.17-1.41-.07-.12-.27-.2-.57-.35Z"
                  fill="#FFFFFF"
                />
              </svg>
            </span>
            <span>WhatsApp</span>
          </div>

          {/* Campus ERP */}
          <div className="flex flex-col items-center justify-center gap-2 rounded-[18px] border border-border bg-white px-2.5 py-[18px] text-[12px] font-semibold text-ink shadow-[0_4px_12px_rgba(6,6,6,0.04)] transition-all duration-300 hover:-translate-y-[3px] hover:border-brand">
            <span
              className="grid h-9 w-9 place-items-center rounded-[10px] bg-brand-soft"
              aria-hidden="true"
            >
              <svg width="24" height="24" viewBox="0 0 24 24" fill="none">
                <path d="M3 9.5L12 4L21 9.5H3Z" fill="#004AAD" />
                <rect
                  x="5"
                  y="11"
                  width="2.5"
                  height="7.5"
                  rx="0.7"
                  fill="#004AAD"
                />
                <rect
                  x="10.75"
                  y="11"
                  width="2.5"
                  height="7.5"
                  rx="0.7"
                  fill="#FFA51F"
                />
                <rect
                  x="16.5"
                  y="11"
                  width="2.5"
                  height="7.5"
                  rx="0.7"
                  fill="#004AAD"
                />
                <rect
                  x="2.5"
                  y="19.5"
                  width="19"
                  height="2"
                  rx="1"
                  fill="#060606"
                />
              </svg>
            </span>
            <span>Campus ERP</span>
          </div>

          {/* REST / JSON */}
          <div className="flex flex-col items-center justify-center gap-2 rounded-[18px] border border-border bg-white px-2.5 py-[18px] text-[12px] font-semibold text-ink shadow-[0_4px_12px_rgba(6,6,6,0.04)] transition-all duration-300 hover:-translate-y-[3px] hover:border-brand">
            <span
              className="grid h-9 w-9 place-items-center rounded-[10px] bg-accent-soft"
              aria-hidden="true"
            >
              <svg width="24" height="24" viewBox="0 0 24 24" fill="none">
                <rect
                  x="2"
                  y="2"
                  width="20"
                  height="20"
                  rx="6"
                  fill="#060606"
                />
                <path
                  d="M9.5 7.5C8.3 7.5 7.8 8.1 7.8 9.2V10.6C7.8 11.4 7.3 11.9 6.5 12C7.3 12.1 7.8 12.6 7.8 13.4V14.8C7.8 15.9 8.3 16.5 9.5 16.5"
                  stroke="#FFA51F"
                  strokeWidth="1.8"
                  strokeLinecap="round"
                />
                <path
                  d="M14.5 7.5C15.7 7.5 16.2 8.1 16.2 9.2V10.6C16.2 11.4 16.7 11.9 17.5 12C16.7 12.1 16.2 12.6 16.2 13.4V14.8C16.2 15.9 15.7 16.5 14.5 16.5"
                  stroke="#6CBEE4"
                  strokeWidth="1.8"
                  strokeLinecap="round"
                />
                <circle cx="12" cy="12" r="1.4" fill="#FFFFFF" />
              </svg>
            </span>
            <span>REST / JSON</span>
          </div>

          {/* Master PDF */}
          <div className="flex flex-col items-center justify-center gap-2 rounded-[18px] border border-border bg-white px-2.5 py-[18px] text-[12px] font-semibold text-ink shadow-[0_4px_12px_rgba(6,6,6,0.04)] transition-all duration-300 hover:-translate-y-[3px] hover:border-brand">
            <span
              className="grid h-9 w-9 place-items-center rounded-[10px] bg-[#fdecec]"
              aria-hidden="true"
            >
              <svg width="24" height="24" viewBox="0 0 24 24" fill="none">
                <path
                  d="M14 2H6C4.9 2 4 2.9 4 4V20C4 21.1 4.9 22 6 22H18C19.1 22 20 21.1 20 20V8L14 2Z"
                  fill="#FFFFFF"
                  stroke="#E5252A"
                  strokeWidth="1.6"
                />
                <path
                  d="M14 2V8H20"
                  fill="#F8C7C8"
                  stroke="#E5252A"
                  strokeWidth="1.4"
                  strokeLinejoin="round"
                />
                <rect
                  x="6"
                  y="13"
                  width="12"
                  height="6"
                  rx="1.5"
                  fill="#E5252A"
                />
                <text
                  x="12"
                  y="17.5"
                  textAnchor="middle"
                  fill="#FFFFFF"
                  fontFamily="Poppins, sans-serif"
                  fontSize="4.8"
                  fontWeight="800"
                >
                  PDF
                </text>
              </svg>
            </span>
            <span>Master PDF</span>
          </div>
        </div>
      </section>
    </div>
  );
}
