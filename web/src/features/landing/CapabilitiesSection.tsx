"use client";

import React from "react";
import { LottiePlayer } from "./LottiePlayer";

export const CAPABILITIES_LOTTIE =
  "https://lottie.host/791bb1b7-3129-4b62-b8b8-27d636238e10/QsnCoN9UYk.lottie";

/**
 * Product overview bands: Meet FeelIQ MCP Core (with CDN Lottie),
 * Every-Semester Hub Diagram (5 local feature image cards), and 4-card Bento Grid.
 */
export function CapabilitiesSection() {
  return (
    <>
      {/* Band 2: Meet FeelIQ MCP Core */}
      <div id="product" className="fq-band-container">
        <section
          aria-labelledby="meet-title"
          className="relative mx-auto grid max-w-[1100px] grid-cols-1 items-center gap-10 overflow-hidden rounded-[24px] border border-border bg-surface px-6 py-9 lg:grid-cols-[1fr_auto] lg:rounded-br-[64px] lg:px-14 lg:py-12"
        >
          <div>
            <h2
              id="meet-title"
              className="flex flex-wrap items-center gap-3.5 text-[clamp(28px,3.2vw,40px)] font-bold tracking-[-0.025em] text-ink"
            >
              <span>Meet</span>
              <span className="inline-flex h-[52px] items-center gap-2.5 rounded-2xl border border-border bg-white pl-2.5 pr-[18px]">
                <img
                  src="/assets/feeliq-emblem.png"
                  alt=""
                  className="h-8 w-8 object-contain"
                  aria-hidden="true"
                />
                <span>
                  <span className="text-brand">Feel</span>
                  <span className="text-accent">IQ</span> MCP
                </span>
              </span>
            </h2>
            <p className="mt-2 text-[clamp(24px,2.8vw,36px)] font-semibold leading-[1.15] tracking-[-0.02em] text-brand">
              Your college schedule, turned into live context.
            </p>
            <p className="mt-[18px] max-w-[540px] text-[16.5px] leading-[1.6] text-[var(--fq-landing-ink-muted)]">
              College timetables pack 8 semesters, split lab batches (B1/B2),
              electives, rooms, and faculty initials into dense multi-page
              PDFs. FeelIQ Technologies’ Timetable Analyzer ingests the whole
              file, builds a relational schedule graph, and answers free-slot
              queries in milliseconds.
            </p>
          </div>

          <div
            className="relative mx-auto grid h-[260px] w-[260px] max-w-full place-items-center sm:h-[320px] sm:w-[320px]"
            aria-hidden="true"
          >
            <LottiePlayer
              src={CAPABILITIES_LOTTIE}
              style={{ width: "100%", height: "100%" }}
            />
          </div>
        </section>
      </div>

      {/* Band 3: Every Schedule, From Every Semester (Hub Diagram) */}
      <div className="fq-band-container">
        <section aria-labelledby="every-title">
          <div className="grid grid-cols-1 items-start gap-3.5 lg:grid-cols-2 lg:gap-8">
            <h2
              id="every-title"
              className="text-[clamp(30px,3.6vw,46px)] font-bold leading-[1.1] tracking-[-0.025em] text-ink"
            >
              Every schedule,
              <br />
              from every semester.
            </h2>
            <p className="pt-1.5 text-[clamp(15.5px,1.3vw,17.5px)] leading-[1.6] text-[var(--fq-landing-ink-muted)]">
              Our MCP engine extracts every semester, section, subject code, lab
              batch, room number, and professor from your master PDF into one
              live graph—so no free slot or conflict is ever missed.
            </p>
          </div>

          <div className="relative mt-10 overflow-hidden rounded-[26px] border border-border bg-surface px-4 py-6 sm:px-6 sm:py-7 lg:pb-8">
            <div className="mx-auto w-full max-w-[900px] overflow-hidden rounded-[20px] border border-border bg-white p-3 sm:p-[18px]">
              <svg
                viewBox="0 0 880 300"
                width="100%"
                fill="none"
                aria-label="Flat 2D FeelIQ AI MCP Server Hub Diagram connecting semester timetables, faculty availability, and classroom clocks"
              >
                <path
                  d="M220 68 H340 V150 H380"
                  stroke="#004AAD"
                  strokeWidth="2"
                  strokeDasharray="5 5"
                />
                <path
                  d="M220 232 H340 V150 H380"
                  stroke="#FFA51F"
                  strokeWidth="2"
                  strokeDasharray="5 5"
                />
                <path
                  d="M660 68 H540 V150 H500"
                  stroke="#004AAD"
                  strokeWidth="2"
                  strokeDasharray="5 5"
                />
                <path
                  d="M660 232 H540 V150 H500"
                  stroke="#FFA51F"
                  strokeWidth="2"
                  strokeDasharray="5 5"
                />
                <path d="M440 71 V92" stroke="#004AAD" strokeWidth="2" />
                <path d="M440 208 V248" stroke="#FFA51F" strokeWidth="2" />

                <image
                  href="/assets/files-icon.png"
                  x="415"
                  y="2"
                  width="50"
                  height="50"
                  preserveAspectRatio="xMidYMid meet"
                />
                <text
                  x="440"
                  y="65"
                  textAnchor="middle"
                  fill="#060606"
                  fontFamily="Poppins, sans-serif"
                  fontSize="13"
                  fontWeight="700"
                >
                  files
                </text>

                <image
                  href="/assets/semester-grids.png"
                  x="96"
                  y="6"
                  width="124"
                  height="124"
                  preserveAspectRatio="xMidYMid meet"
                />
                <text
                  x="158"
                  y="144"
                  textAnchor="middle"
                  fill="#060606"
                  fontFamily="Poppins, sans-serif"
                  fontSize="13"
                  fontWeight="700"
                >
                  Semister
                </text>

                <image
                  href="/assets/faculty-timelines.jpg"
                  x="96"
                  y="158"
                  width="124"
                  height="124"
                  preserveAspectRatio="xMidYMid meet"
                />
                <text
                  x="158"
                  y="296"
                  textAnchor="middle"
                  fill="#060606"
                  fontFamily="Poppins, sans-serif"
                  fontSize="13"
                  fontWeight="700"
                >
                  Faculty
                </text>

                <g transform="translate(382, 92)">
                  <circle
                    cx="58"
                    cy="58"
                    r="56"
                    fill="#004AAD"
                    stroke="#060606"
                    strokeWidth="2.5"
                  />
                  <circle cx="58" cy="58" r="44" fill="#FFFFFF" />
                  <image
                    href="/assets/feeliq-emblem.png"
                    x="26"
                    y="26"
                    width="64"
                    height="64"
                  />
                  <circle
                    cx="2"
                    cy="58"
                    r="5"
                    fill="#FFA51F"
                    stroke="#060606"
                    strokeWidth="1.5"
                  />
                  <circle
                    cx="114"
                    cy="58"
                    r="5"
                    fill="#FFA51F"
                    stroke="#060606"
                    strokeWidth="1.5"
                  />
                  <circle
                    cx="58"
                    cy="2"
                    r="5"
                    fill="#FFA51F"
                    stroke="#060606"
                    strokeWidth="1.5"
                  />
                  <circle
                    cx="58"
                    cy="114"
                    r="5"
                    fill="#FFA51F"
                    stroke="#060606"
                    strokeWidth="1.5"
                  />
                </g>

                <image
                  href="/assets/free-slot-match.png"
                  x="668"
                  y="14"
                  width="108"
                  height="108"
                  preserveAspectRatio="xMidYMid meet"
                />
                <text
                  x="722"
                  y="142"
                  textAnchor="middle"
                  fill="#060606"
                  fontFamily="Poppins, sans-serif"
                  fontSize="13"
                  fontWeight="700"
                >
                  Free slot match
                </text>

                <image
                  href="/assets/rooms-labs.jpg"
                  x="660"
                  y="158"
                  width="124"
                  height="124"
                  preserveAspectRatio="xMidYMid meet"
                />
                <text
                  x="722"
                  y="296"
                  textAnchor="middle"
                  fill="#060606"
                  fontFamily="Poppins, sans-serif"
                  fontSize="13"
                  fontWeight="700"
                >
                  Rooms &amp; Labs
                </text>

                <g transform="translate(335, 248)">
                  <rect width="210" height="38" rx="19" fill="#060606" />
                  <circle cx="20" cy="19" r="5" fill="#FFA51F" />
                  <text
                    x="34"
                    y="23"
                    fill="#FFFFFF"
                    fontFamily="JetBrains Mono, monospace"
                    fontSize="10"
                    fontWeight="600"
                  >
                    https://timetable.feeliq.in/mcp
                  </text>
                </g>
              </svg>
            </div>
          </div>
        </section>
      </div>

      {/* Band 4: A Timetable That Answers Itself (4-Card Bento Grid) */}
      <div className="fq-band-container">
        <section aria-labelledby="bento-title">
          <h2
            id="bento-title"
            className="text-center text-[clamp(30px,3.6vw,46px)] font-bold leading-[1.1] tracking-[-0.025em] text-ink"
          >
            A timetable that answers itself.
          </h2>

          <div className="mt-11 grid grid-cols-1 gap-5 min-[900px]:grid-cols-2">
            {/* Bento 1 */}
            <article className="flex min-h-[410px] flex-col justify-between overflow-hidden rounded-[24px] border border-border bg-white px-7 py-8 transition-transform duration-300 hover:-translate-y-1 sm:px-9 sm:py-9">
              <div>
                <h3 className="text-[21px] font-bold tracking-[-0.015em] text-ink">
                  All semesters, one PDF upload
                </h3>
                <p className="mt-2.5 max-w-[450px] text-[15.5px] leading-[1.55] text-[var(--fq-landing-ink-muted)]">
                  Drop a 40-page merged college PDF; every semester, section,
                  subject code, and faculty initial is extracted automatically.
                </p>
              </div>
              <div className="mt-6">
                <div className="rounded-[18px] border border-border bg-white px-[18px] py-4 shadow-[0_10px_26px_-12px_rgba(6,6,6,0.08)]">
                  <svg
                    viewBox="0 0 420 56"
                    width="100%"
                    fill="none"
                    className="mb-2.5"
                    aria-hidden="true"
                  >
                    <rect
                      x="0"
                      y="4"
                      width="128"
                      height="48"
                      rx="10"
                      fill="#F4F7FC"
                      stroke="#E2E8F2"
                    />
                    <rect
                      x="12"
                      y="14"
                      width="34"
                      height="15"
                      rx="5"
                      fill="#FFA51F"
                    />
                    <text
                      x="19"
                      y="25"
                      fill="#060606"
                      fontFamily="JetBrains Mono, monospace"
                      fontSize="8.5"
                      fontWeight="700"
                    >
                      PDF
                    </text>
                    <rect
                      x="52"
                      y="16"
                      width="62"
                      height="6"
                      rx="3"
                      fill="#004AAD"
                    />
                    <rect
                      x="12"
                      y="34"
                      width="102"
                      height="6"
                      rx="3"
                      fill="#060606"
                      fillOpacity="0.25"
                    />
                    <path
                      d="M138 28H162"
                      stroke="#004AAD"
                      strokeWidth="2"
                      strokeLinecap="round"
                    />
                    <path
                      d="M157 23L163 28L157 33"
                      stroke="#004AAD"
                      strokeWidth="2"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                    <rect
                      x="172"
                      y="4"
                      width="248"
                      height="48"
                      rx="10"
                      fill="#EAF2FF"
                      stroke="#004AAD"
                    />
                    <circle cx="192" cy="28" r="8" fill="#FFA51F" />
                    <rect
                      x="208"
                      y="20"
                      width="120"
                      height="7"
                      rx="3.5"
                      fill="#004AAD"
                    />
                    <rect
                      x="208"
                      y="32"
                      width="180"
                      height="6"
                      rx="3"
                      fill="#060606"
                      fillOpacity="0.45"
                    />
                  </svg>
                  <div className="flex items-center justify-between gap-2.5 rounded-[10px] border border-[#060606]/6 bg-surface px-3 py-2 text-[12.5px]">
                    <span>
                      <strong>1st–4th Sem</strong> · Cycle A &amp; B (12
                      Sections)
                    </span>
                    <span className="font-mono text-[11px] font-semibold text-brand">
                      ✓ Indexed
                    </span>
                  </div>
                  <div className="mt-2 flex items-center justify-between gap-2.5 rounded-[10px] border border-[#060606]/6 bg-surface px-3 py-2 text-[12.5px]">
                    <span>
                      <strong>5th–8th Sem</strong> · CSE, ISE, ECE, ME (16
                      Sections)
                    </span>
                    <span className="font-mono text-[11px] font-semibold text-brand">
                      ✓ Indexed
                    </span>
                  </div>
                </div>
              </div>
            </article>

            {/* Bento 2 */}
            <article className="flex min-h-[410px] flex-col justify-between overflow-hidden rounded-[24px] border border-border bg-white px-7 py-8 transition-transform duration-300 hover:-translate-y-1 sm:px-9 sm:py-9">
              <div>
                <h3 className="text-[21px] font-bold tracking-[-0.015em] text-ink">
                  Instant free-faculty lookup
                </h3>
                <p className="mt-2.5 max-w-[450px] text-[15.5px] leading-[1.55] text-[var(--fq-landing-ink-muted)]">
                  Filter by day, period, department, or subject expertise—see
                  who is free vs. in lecture or lab in milliseconds.
                </p>
              </div>
              <div className="mt-6">
                <div className="rounded-[18px] border border-border bg-white px-[18px] py-4 shadow-[0_10px_26px_-12px_rgba(6,6,6,0.08)]">
                  <div className="mb-2.5 font-mono text-[11.5px] text-[var(--fq-landing-ink-muted)]">
                    QUERY: Tuesday · Period 3 (11:15 – 12:10)
                  </div>
                  <div className="flex items-center justify-between gap-2.5 rounded-[10px] border border-[#060606]/6 bg-surface px-3 py-2 text-[12.5px]">
                    <div>
                      <strong>Dr. Ananya Rao</strong>
                      <div className="text-[11px] text-[var(--fq-landing-ink-muted)]">
                        CSE · Operating Systems
                      </div>
                    </div>
                    <span className="inline-flex h-[23px] items-center gap-1 whitespace-nowrap rounded-full bg-brand-soft px-2.5 text-[11px] font-semibold text-brand">
                      ● FREE (2 hrs)
                    </span>
                  </div>
                  <div className="mt-2 flex items-center justify-between gap-2.5 rounded-[10px] border border-[#060606]/6 bg-surface px-3 py-2 text-[12.5px]">
                    <div>
                      <strong>Prof. Karthik M.</strong>
                      <div className="text-[11px] text-[var(--fq-landing-ink-muted)]">
                        ISE · Database Systems
                      </div>
                    </div>
                    <span className="inline-flex h-[23px] items-center gap-1 whitespace-nowrap rounded-full bg-brand-soft px-2.5 text-[11px] font-semibold text-brand">
                      ● FREE (1 hr)
                    </span>
                  </div>
                </div>
              </div>
            </article>

            {/* Bento 3 */}
            <article className="flex min-h-[410px] flex-col justify-between overflow-hidden rounded-[24px] border border-border bg-white px-7 py-8 transition-transform duration-300 hover:-translate-y-1 sm:px-9 sm:py-9">
              <div>
                <h3 className="text-[21px] font-bold tracking-[-0.015em] text-ink">
                  Zero-clash verification
                </h3>
                <p className="mt-2.5 max-w-[450px] text-[15.5px] leading-[1.55] text-[var(--fq-landing-ink-muted)]">
                  Automatically flags double-booked faculty, overlapping lab
                  batches, and room collisions across departments.
                </p>
              </div>
              <div className="mt-6">
                <div className="rounded-[18px] border border-border bg-white px-[18px] py-4 shadow-[0_10px_26px_-12px_rgba(6,6,6,0.08)]">
                  <div className="mb-2.5 font-mono text-[11.5px] text-[#9e5d00]">
                    CONFLICT AUDIT · 28 SECTIONS SCANNED
                  </div>
                  <div className="flex items-center justify-between gap-2.5 rounded-[10px] border border-[#060606]/6 bg-surface px-3 py-2 text-[12.5px]">
                    <span>
                      <strong>Lab-302</strong> · B1 &amp; B2 Batch Overlap
                    </span>
                    <span className="inline-flex h-[23px] items-center gap-1 whitespace-nowrap rounded-full bg-accent-soft px-2.5 text-[11px] font-semibold text-[#9e5d00]">
                      ⚠ Resolved
                    </span>
                  </div>
                  <div className="mt-2 flex items-center justify-between gap-2.5 rounded-[10px] border border-[#060606]/6 bg-surface px-3 py-2 text-[12.5px]">
                    <span>
                      <strong>Faculty Double-Booking</strong> · All Depts
                    </span>
                    <span className="inline-flex h-[23px] items-center gap-1 whitespace-nowrap rounded-full bg-brand-soft px-2.5 text-[11px] font-semibold text-brand">
                      ✓ 0 Clashes
                    </span>
                  </div>
                </div>
              </div>
            </article>

            {/* Bento 4 */}
            <article className="flex min-h-[410px] flex-col justify-between overflow-hidden rounded-[24px] border border-border bg-white px-7 py-8 transition-transform duration-300 hover:-translate-y-1 sm:px-9 sm:py-9">
              <div>
                <h3 className="text-[21px] font-bold tracking-[-0.015em] text-ink">
                  MCP-native by default
                </h3>
                <p className="mt-2.5 max-w-[450px] text-[15.5px] leading-[1.55] text-[var(--fq-landing-ink-muted)]">
                  Connect your timetable directly to Claude Desktop, Cursor, or
                  your college's internal web portal via Model Context
                  Protocol.
                </p>
              </div>
              <div className="mt-6">
                <div className="rounded-[18px] border border-border bg-white px-[18px] py-4 font-mono text-[12px] shadow-[0_10px_26px_-12px_rgba(6,6,6,0.08)]">
                  <div className="mb-2 text-[var(--fq-landing-ink-muted)]">
                    {"// FeelIQ MCP Server Tool Invocation"}
                  </div>
                  <div className="rounded-xl bg-ink px-3.5 py-3 leading-[1.55] text-white">
                    <span className="text-accent">feeliq_mcp.call</span>(
                    <span className="text-[#6cbee4]">
                      &quot;get_free_faculty&quot;
                    </span>
                    , {"{"}
                    <br />
                    &nbsp;&nbsp;day: <span className="text-accent">&quot;Tuesday&quot;</span>
                    , slot: <span className="text-accent">&quot;11:15&quot;</span>
                    <br />
                    {"}"}) → <span className="text-accent">4 available</span>
                  </div>
                </div>
              </div>
            </article>
          </div>
        </section>
      </div>
    </>
  );
}
