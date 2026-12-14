import React from "react";
import Link from "next/link";

const SECURITY_PILLARS = [
  {
    title: "College data stays yours",
    description:
      "Never used to train public models, and never shared outside your institution.",
  },
  {
    title: "Controlled MCP permissions",
    description:
      "Role-based read and write scopes for HODs, coordinators, and faculty.",
  },
  {
    title: "Instant PDF deletion",
    description:
      "Re-upload revised semester timetables or purge records any time with one click.",
  },
  {
    title: "Encrypted by design",
    description:
      "End-to-end TLS 1.3 in transit and AES-256 encrypted storage at rest.",
  },
];

/**
 * Dark security shield band, final horizon CTA, and FeelIQ Technologies footer.
 */
export function SecurityAndCta() {
  return (
    <>
      {/* Band 9: Dark Security Shield Section */}
      <div id="security" className="fq-band-container">
        <section
          aria-labelledby="security-title"
          className="relative overflow-hidden rounded-[24px] bg-ink px-6 py-12 text-center text-white sm:px-12 sm:pb-[72px] sm:pt-16"
        >
          <svg
            className="pointer-events-none absolute left-1/2 top-0 h-[360px] w-[1100px] -translate-x-1/2 opacity-85"
            viewBox="0 0 1100 360"
            fill="none"
            aria-hidden="true"
          >
            <path
              d="M980 280 L760 200 C752 197 747 190 747 182 V40"
              stroke="rgba(255,255,255,0.16)"
              strokeWidth="1.5"
            />
            <path
              d="M120 280 L340 200 C348 197 353 190 353 182 V40"
              stroke="rgba(255,255,255,0.16)"
              strokeWidth="1.5"
            />
            <path
              d="M910 320 L710 215 C704 212 700 206 700 199 V70"
              stroke="rgba(0,74,173,0.45)"
              strokeWidth="1.5"
            />
            <path
              d="M190 320 L390 215 C396 212 400 206 400 199 V70"
              stroke="rgba(0,74,173,0.45)"
              strokeWidth="1.5"
            />
            <path
              d="M820 340 L650 235 C645 232 642 226 642 220 V110"
              stroke="rgba(255,165,31,0.38)"
              strokeWidth="1.5"
            />
            <path
              d="M280 340 L450 235 C455 232 458 226 458 220 V110"
              stroke="rgba(255,165,31,0.38)"
              strokeWidth="1.5"
            />
          </svg>

          <div
            className="relative z-[2] mx-auto mb-5 grid h-[250px] w-[210px] place-items-center"
            aria-hidden="true"
          >
            <svg width="210" height="250" viewBox="515 88 270 324" fill="none">
              <path
                d="M636.218 98.8912L537.601 136.7C530.042 139.604 525.047 146.874 525.047 154.992V247.773C525.047 273.743 535.331 298.644 553.645 317.001L631.76 395.335C641.93 405.534 658.405 405.534 668.575 395.335L746.722 317.001C765.036 298.636 775.329 273.727 775.329 247.757V154.992C775.329 146.874 770.333 139.596 762.775 136.7L664.108 98.8831C655.126 95.44 645.2 95.44 636.218 98.8831V98.8912Z"
                fill="#12161F"
                stroke="#004AAD"
                strokeWidth="3.5"
              />
              <path
                d="M640 124L560 154.5C554 156.8 550 162.5 550 169V243C550 264 558.4 284 573.2 299L636 362C644 370 656.5 370 664.5 362L727.2 299C742 284 750.4 264 750.4 243V169C750.4 162.5 746.4 156.8 740.4 154.5L660.5 124C653.8 121.4 646.5 121.4 640 124Z"
                fill="#060606"
                stroke="#FFA51F"
                strokeWidth="2"
              />
              <image
                href="/assets/feeliq-emblem.png"
                x="598"
                y="190"
                width="104"
                height="104"
              />
            </svg>
          </div>

          <h2
            id="security-title"
            className="relative z-[2] text-[clamp(32px,3.8vw,46px)] font-bold tracking-[-0.025em] text-white"
          >
            Private and secure.
          </h2>
          <p className="relative z-[2] mt-3 text-[16.5px] text-white/72">
            Ethical Technology by FeelIQ Technologies — built so colleges can
            upload institutional schedules with absolute integrity.
          </p>

          <div className="relative z-[2] mx-auto mt-[52px] grid max-w-[1000px] grid-cols-1 gap-7 text-center sm:grid-cols-2 sm:text-left lg:grid-cols-4">
            {SECURITY_PILLARS.map((pillar) => (
              <div key={pillar.title}>
                <h3 className="text-[15.5px] font-semibold text-accent">
                  {pillar.title}
                </h3>
                <p className="mt-2 text-[13.5px] leading-[1.55] text-white/72">
                  {pillar.description}
                </p>
              </div>
            ))}
          </div>
        </section>
      </div>

      {/* Band 10: Final CTA */}
      <section
        id="cta"
        aria-labelledby="final-cta-title"
        className="relative mt-[var(--fq-landing-gap)] overflow-hidden px-[var(--fq-landing-gutter)] pt-10 text-center"
      >
        <div className="relative z-[3] mx-auto max-w-[580px]">
          <h2
            id="final-cta-title"
            className="text-[clamp(30px,3.6vw,46px)] font-bold leading-[1.1] tracking-[-0.025em] text-ink"
          >
            Let your timetable answer itself.
          </h2>
          <p className="mt-4 text-[16.5px] leading-[1.6] text-[var(--fq-landing-ink-muted)]">
            Stop flipping through 40-page PDFs when a lecturer takes leave. Upload
            your college timetable to FeelIQ’s AI-powered MCP server and find
            free faculty in seconds.
          </p>
          <div className="mt-[26px] flex flex-wrap justify-center gap-3">
            <Link
              href="/studio"
              className="fq-pill-btn h-[50px] bg-brand px-[26px] text-[15px] text-white hover:bg-brand-hover"
            >
              Open Studio
            </Link>
            <a
              href="/mcp/docs"
              target="_blank"
              rel="noopener noreferrer"
              className="fq-pill-btn h-[50px] bg-white px-[26px] text-[15px] text-ink shadow-[inset_0_0_0_1px_var(--fq-landing-line-strong)] hover:bg-ink hover:text-white hover:shadow-[inset_0_0_0_1px_var(--color-ink)]"
            >
              MCP-API Docs
            </a>
          </div>
        </div>
      </section>

      {/* Band 11: Official FeelIQ Technologies Footer */}
      <footer className="mx-auto max-w-[var(--fq-landing-page)] overflow-hidden px-[var(--fq-landing-gutter)] pt-[68px]">
        <div className="flex flex-wrap justify-between gap-12">
          <div>
            <Link
              href="#top"
              className="inline-flex items-center gap-2.5"
              aria-label="FeelIQ Technologies — home"
            >
              <img
                src="/assets/feeliq-logo.png"
                alt="FeelIQ Technologies"
                className="h-[42px] w-auto"
              />
            </Link>
            <p className="mt-3.5 text-[14px] font-semibold text-brand">
              Smarter Tech. Stronger Growth.
            </p>
            <p className="mt-2 max-w-[340px] text-[13px] leading-[1.6] text-[var(--fq-landing-ink-muted)]">
              #163/32, Adithya Homes Paradise, Janthagondanahalli, Bangalore,
              Karnataka, India – 560087
            </p>
            <p className="mt-3 text-[13px] text-[var(--fq-landing-ink-soft)]">
              © 2026 FeelIQ Technologies. All rights reserved.
            </p>
          </div>

          <nav className="flex flex-wrap gap-14" aria-label="Footer">
            <div>
              <p className="mb-4 text-[13px] font-semibold text-brand">
                Product
              </p>
              <ul className="flex flex-col gap-3 text-[13.5px] font-medium text-ink">
                <li>
                  <a
                    href="#product"
                    className="hover:text-brand hover:underline hover:underline-offset-[3px]"
                  >
                    Timetable Analyzer
                  </a>
                </li>
                <li>
                  <a
                    href="#mcp-engine"
                    className="hover:text-brand hover:underline hover:underline-offset-[3px]"
                  >
                    MCP Server
                  </a>
                </li>
              </ul>
            </div>

            <div>
              <p className="mb-4 text-[13px] font-semibold text-brand">
                Ecosystem
              </p>
              <ul className="flex flex-col gap-3 text-[13.5px] font-medium text-ink">
                <li>
                  <a
                    href="https://www.feeliq.in"
                    target="_blank"
                    rel="noopener noreferrer"
                    className="hover:text-brand hover:underline hover:underline-offset-[3px]"
                  >
                    FeelIQ Platform
                  </a>
                </li>
                <li>
                  <Link
                    href="/studio"
                    className="hover:text-brand hover:underline hover:underline-offset-[3px]"
                  >
                    Developer Studio
                  </Link>
                </li>
                <li>
                  <a
                    href="#security"
                    className="hover:text-brand hover:underline hover:underline-offset-[3px]"
                  >
                    Ethical AI &amp; Security
                  </a>
                </li>
                <li>
                  <a
                    href="/mcp/docs"
                    target="_blank"
                    rel="noopener noreferrer"
                    className="hover:text-brand hover:underline hover:underline-offset-[3px]"
                  >
                    MCP-API Docs
                  </a>
                </li>
              </ul>
            </div>

            <div>
              <p className="mb-4 text-[13px] font-semibold text-brand">
                Contact FeelIQ
              </p>
              <ul className="flex flex-col gap-3 text-[13.5px] font-medium text-ink">
                <li>
                  <a
                    href="https://www.feeliq.in"
                    target="_blank"
                    rel="noopener noreferrer"
                    className="hover:text-brand hover:underline hover:underline-offset-[3px]"
                  >
                    www.feeliq.in
                  </a>
                </li>
                <li>
                  <a
                    href="mailto:pvn.pradeep@feeliq.in"
                    className="hover:text-brand hover:underline hover:underline-offset-[3px]"
                  >
                    pvn.pradeep@feeliq.in
                  </a>
                </li>
                <li>
                  <a
                    href="tel:+916361691081"
                    className="hover:text-brand hover:underline hover:underline-offset-[3px]"
                  >
                    +91 6361691081
                  </a>
                </li>
              </ul>
            </div>
          </nav>
        </div>

        <div
          className="mt-14 select-none whitespace-nowrap text-center text-[clamp(38px,9.2vw,132px)] font-extrabold leading-[0.85] tracking-[-0.03em] text-brand-soft"
          aria-hidden="true"
        >
          FEELIQ TECHNOLOGIES
        </div>
      </footer>
    </>
  );
}
