"use client";

import React from "react";
import Link from "next/link";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { Button } from "@feeliq/ui";
import { LottiePlayer } from "./LottiePlayer";

export interface HeroDeckCard {
  id: string;
  source: string;
  meta: string;
  badge: string;
  title: string;
  body: string;
  chips: string[];
}

export const HERO_LOTTIE_LEFT =
  "https://lottie.host/bf28bff7-f554-4ccb-8665-de47add33f90/rm44ygJr0R.lottie";
export const HERO_LOTTIE_RIGHT =
  "https://lottie.host/2ef98387-d181-4b77-a616-c7cc27e3ccb4/rHzCanx2mF.lottie";

export const HERO_DECK_CARDS: HeroDeckCard[] = [
  {
    id: "card-1",
    source: "FeelIQ MCP · Proxy Finder",
    meta: "Master_Timetable_2026.pdf · Tue 11:15 AM",
    badge: "Proxy Needed",
    title:
      "Who is free on Tuesday 11:15 AM to cover 5th Sem CSE-B (Operating Systems)?",
    body: "Prof. Meera Rao is on medical leave. FeelIQ MCP scanned 8 semesters & 68 faculty timelines to locate qualified substitutes.",
    chips: ["Sem 5 · CSE-B", "Room LH-304", "3 Faculty Free"],
  },
  {
    id: "card-2",
    source: "FeelIQ MCP · Lab & Room Audit",
    meta: "All Departments · Wednesday 2:00 PM",
    badge: "Room Check",
    title:
      "Find an unoccupied computer lab for 3rd Sem ISE-A extra workshop (2:00 – 4:00 PM)",
    body: "Cross-checking B1/B2 practical batches across CSE, ISE, and AI&ML departments for a continuous 2-hour block.",
    chips: ["Sem 3 · ISE-A", "2-Hour Lab", "Zero Clashes"],
  },
  {
    id: "card-3",
    source: "FeelIQ MCP · Workload & Clash Guard",
    meta: "Full Semester Audit · 68 Faculty",
    badge: "Clash Alert",
    title:
      "Verify Prof. Karthik M.’s weekly load across 3rd Sem Theory & 7th Sem Project Lab",
    body: "Ensuring total weekly contact hours stay within AICTE norms and no back-to-back cross-block room transitions occur.",
    chips: ["16 Hrs / Week", "3 Semesters", "0 Clashes"],
  },
];

export interface HeroSectionProps {
  cards?: HeroDeckCard[];
}

/**
 * Hero band with flanking CDN Lottie animations, primary CTAs, flat vector
 * pipeline banner, and interactive stacked MCP card deck.
 */
export function HeroSection({ cards = HERO_DECK_CARDS }: HeroSectionProps) {
  const [activeIndex, setActiveIndex] = React.useState(0);
  const cycleNext = () => {
    setActiveIndex((prev) => (prev + 1) % cards.length);
  };

  const cyclePrev = () => {
    setActiveIndex((prev) => (prev - 1 + cards.length) % cards.length);
  };

  return (
    <section
      id="top"
      aria-labelledby="hero-title"
      className="relative overflow-x-clip border-b border-border bg-surface px-[var(--fq-landing-gutter)] pb-[68px] pt-[108px] md:pb-24 md:pt-[142px]"
    >
      {/* Left Lottie Animation Flank */}
      <div
        className="fq-drift-slow pointer-events-none absolute -left-6 top-[132px] z-[1] hidden w-[250px] opacity-35 min-[900px]:block xl:left-[max(12px,calc(50%-720px))] xl:w-[360px] xl:opacity-100"
        aria-hidden="true"
      >
        <LottiePlayer src={HERO_LOTTIE_LEFT} style={{ aspectRatio: "1 / 1" }} />
      </div>

      {/* Right Lottie Animation Flank */}
      <div
        className="fq-drift-delayed pointer-events-none absolute -right-6 top-[132px] z-[1] hidden w-[250px] opacity-35 min-[900px]:block xl:right-[max(12px,calc(50%-720px))] xl:w-[360px] xl:opacity-100"
        aria-hidden="true"
      >
        <LottiePlayer
          src={HERO_LOTTIE_RIGHT}
          style={{ aspectRatio: "1 / 1" }}
        />
      </div>

      <div className="relative z-[3] mx-auto max-w-[980px] text-center">
        <h1
          id="hero-title"
          className="mx-auto max-w-[880px] text-[clamp(36px,5vw,62px)] font-bold leading-[1.1] tracking-[-0.025em] text-ink"
        >
          Your college timetable,
          <br />
          <span className="text-brand">finally queryable.</span>
        </h1>

        <p className="mx-auto mt-[18px] max-w-[600px] text-balance text-[clamp(15px,1.25vw,17px)] leading-[1.6] text-[var(--fq-landing-ink-muted)]">
          Upload your college timetable PDF once. FeelIQ’s AI-powered MCP server
          parses all semesters, classes, subjects, and faculty slots—and
          instantly tells you who is free.
        </p>

        <div className="mt-7 flex flex-wrap items-center justify-center gap-3">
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

        {/* Crisp Flat 2D Vector Illustration Banner */}
        <div className="mx-auto mt-10 max-w-[750px] rounded-[26px] border border-border bg-white p-4 shadow-[0_12px_32px_-16px_rgba(6,6,6,0.12)]">
          <svg
            viewBox="0 0 720 220"
            width="100%"
            fill="none"
            aria-label="Master PDF Timetable parsed by FeelIQ AI MCP Engine into weekly schedule grid and free faculty cards"
          >
            <rect width="720" height="220" rx="16" fill="#F4F7FC" />
            <g stroke="#004AAD" strokeOpacity="0.06" strokeWidth="1">
              <line x1="0" y1="55" x2="720" y2="55" />
              <line x1="0" y1="110" x2="720" y2="110" />
              <line x1="0" y1="165" x2="720" y2="165" />
              <line x1="180" y1="0" x2="180" y2="220" />
              <line x1="360" y1="0" x2="360" y2="220" />
              <line x1="540" y1="0" x2="540" y2="220" />
            </g>

            {/* Left: Master College Timetable PDF Stack */}
            <g transform="translate(26, 26)">
              <rect
                x="8"
                y="8"
                width="146"
                height="160"
                rx="14"
                fill="#E2E8F2"
              />
              <rect
                x="0"
                y="0"
                width="146"
                height="160"
                rx="14"
                fill="#FFFFFF"
                stroke="#060606"
                strokeWidth="2"
              />
              <rect
                x="14"
                y="14"
                width="44"
                height="18"
                rx="6"
                fill="#FFA51F"
              />
              <text
                x="24"
                y="26"
                fill="#060606"
                fontFamily="JetBrains Mono, monospace"
                fontSize="9.5"
                fontWeight="700"
              >
                PDF
              </text>
              <rect
                x="66"
                y="18"
                width="64"
                height="9"
                rx="4.5"
                fill="#004AAD"
              />
              <rect
                x="14"
                y="42"
                width="118"
                height="22"
                rx="5"
                fill="#EAF2FF"
              />
              <rect x="20" y="50" width="52" height="6" rx="3" fill="#004AAD" />
              <rect x="82" y="50" width="40" height="6" rx="3" fill="#FFA51F" />
              <rect
                x="14"
                y="70"
                width="118"
                height="22"
                rx="5"
                fill="#F4F7FC"
              />
              <rect
                x="20"
                y="78"
                width="64"
                height="6"
                rx="3"
                fill="#060606"
                fillOpacity="0.35"
              />
              <rect
                x="14"
                y="98"
                width="118"
                height="22"
                rx="5"
                fill="#FFF7EB"
              />
              <rect
                x="20"
                y="106"
                width="48"
                height="6"
                rx="3"
                fill="#060606"
                fillOpacity="0.45"
              />
              <rect
                x="14"
                y="126"
                width="118"
                height="20"
                rx="5"
                fill="#F4F7FC"
              />
              <rect
                x="20"
                y="133"
                width="76"
                height="6"
                rx="3"
                fill="#004AAD"
                fillOpacity="0.4"
              />
            </g>

            {/* Circuit Connectors (Left -> Center) */}
            <path
              d="M180 76 H226 V96 H244"
              stroke="#004AAD"
              strokeWidth="2"
              strokeLinecap="round"
            />
            <path
              d="M180 110 H244"
              stroke="#FFA51F"
              strokeWidth="2.2"
              strokeLinecap="round"
            />
            <path
              d="M180 144 H226 V124 H244"
              stroke="#004AAD"
              strokeWidth="2"
              strokeLinecap="round"
            />
            <circle cx="226" cy="76" r="4" fill="#FFA51F" />
            <circle cx="226" cy="144" r="4" fill="#004AAD" />

            {/* Center: FeelIQ AI + MCP Parser Node + Structured Weekly Matrix */}
            <g transform="translate(248, 22)">
              <rect
                x="0"
                y="0"
                width="224"
                height="176"
                rx="18"
                fill="#FFFFFF"
                stroke="#004AAD"
                strokeWidth="2"
              />
              <rect
                x="0"
                y="0"
                width="224"
                height="36"
                rx="16"
                fill="#004AAD"
              />
              <circle cx="20" cy="18" r="6" fill="#FFA51F" />
              <text
                x="34"
                y="22"
                fill="#FFFFFF"
                fontFamily="Poppins, sans-serif"
                fontSize="11"
                fontWeight="600"
              >
                FeelIQ MCP
              </text>

              <g transform="translate(14, 48)">
                <rect
                  x="0"
                  y="0"
                  width="45"
                  height="24"
                  rx="6"
                  fill="#EAF2FF"
                />
                <rect
                  x="50"
                  y="0"
                  width="45"
                  height="24"
                  rx="6"
                  fill="#FFF7EB"
                  stroke="#FFA51F"
                />
                <rect
                  x="100"
                  y="0"
                  width="45"
                  height="24"
                  rx="6"
                  fill="#F4F7FC"
                />
                <rect
                  x="150"
                  y="0"
                  width="45"
                  height="24"
                  rx="6"
                  fill="#EAF2FF"
                />

                <rect
                  x="0"
                  y="30"
                  width="45"
                  height="24"
                  rx="6"
                  fill="#F4F7FC"
                />
                <rect
                  x="50"
                  y="30"
                  width="45"
                  height="24"
                  rx="6"
                  fill="#EAF2FF"
                />
                <rect
                  x="100"
                  y="30"
                  width="45"
                  height="24"
                  rx="6"
                  fill="#FFF7EB"
                  stroke="#FFA51F"
                />
                <rect
                  x="150"
                  y="30"
                  width="45"
                  height="24"
                  rx="6"
                  fill="#F4F7FC"
                />

                <rect
                  x="0"
                  y="60"
                  width="45"
                  height="24"
                  rx="6"
                  fill="#FFF7EB"
                  stroke="#FFA51F"
                />
                <rect
                  x="50"
                  y="60"
                  width="45"
                  height="24"
                  rx="6"
                  fill="#F4F7FC"
                />
                <rect
                  x="100"
                  y="60"
                  width="45"
                  height="24"
                  rx="6"
                  fill="#EAF2FF"
                />
                <rect
                  x="150"
                  y="60"
                  width="45"
                  height="24"
                  rx="6"
                  fill="#FFF7EB"
                  stroke="#FFA51F"
                />

                <rect
                  x="0"
                  y="90"
                  width="195"
                  height="22"
                  rx="8"
                  fill="#060606"
                />
                <text
                  x="14"
                  y="104"
                  fill="#FFA51F"
                  fontFamily="JetBrains Mono, monospace"
                  fontSize="7"
                  fontWeight="600"
                >
                  get_free_faculty(Tue, 11:15) → 4
                </text>
              </g>
            </g>

            {/* Circuit Connectors (Center -> Right) */}
            <path
              d="M472 78 H516"
              stroke="#004AAD"
              strokeWidth="2"
              strokeLinecap="round"
            />
            <path
              d="M472 142 H516"
              stroke="#FFA51F"
              strokeWidth="2.2"
              strokeLinecap="round"
            />
            <circle cx="494" cy="78" r="4" fill="#004AAD" />
            <circle cx="494" cy="142" r="4" fill="#FFA51F" />

            {/* Right: Free Faculty Availability Cards */}
            <g transform="translate(518, 28)">
              <rect
                x="0"
                y="0"
                width="176"
                height="74"
                rx="14"
                fill="#FFFFFF"
                stroke="#060606"
                strokeWidth="1.8"
              />
              <circle cx="26" cy="28" r="13" fill="#004AAD" />
              <text
                x="20"
                y="32"
                fill="#FFFFFF"
                fontFamily="Poppins, sans-serif"
                fontSize="10"
                fontWeight="700"
              >
                AR
              </text>
              <rect x="46" y="18" width="84" height="8" rx="4" fill="#060606" />
              <rect
                x="46"
                y="31"
                width="60"
                height="6"
                rx="3"
                fill="#060606"
                fillOpacity="0.4"
              />
              <rect
                x="14"
                y="48"
                width="148"
                height="18"
                rx="9"
                fill="#FFF7EB"
              />
              <circle cx="26" cy="57" r="4" fill="#FFA51F" />
              <text
                x="36"
                y="60"
                fill="#060606"
                fontFamily="Poppins, sans-serif"
                fontSize="9"
                fontWeight="700"
              >
                FREE · Tue 11:15 AM
              </text>

              <rect
                x="0"
                y="88"
                width="176"
                height="74"
                rx="14"
                fill="#FFFFFF"
                stroke="#060606"
                strokeWidth="1.8"
              />
              <circle cx="26" cy="116" r="13" fill="#FFA51F" />
              <text
                x="19"
                y="120"
                fill="#060606"
                fontFamily="Poppins, sans-serif"
                fontSize="10"
                fontWeight="700"
              >
                KM
              </text>
              <rect
                x="46"
                y="106"
                width="92"
                height="8"
                rx="4"
                fill="#060606"
              />
              <rect
                x="46"
                y="119"
                width="68"
                height="6"
                rx="3"
                fill="#060606"
                fillOpacity="0.4"
              />
              <rect
                x="14"
                y="136"
                width="148"
                height="18"
                rx="9"
                fill="#EAF2FF"
              />
              <circle cx="26" cy="145" r="4" fill="#004AAD" />
              <text
                x="36"
                y="148"
                fill="#004AAD"
                fontFamily="Poppins, sans-serif"
                fontSize="9"
                fontWeight="700"
              >
                FREE · Proxy Ready
              </text>
            </g>
          </svg>
        </div>

        {/* Interactive Stacked MCP Timetable Card Showcase */}
        <div
          className="relative z-[4] mx-auto mt-[42px] max-w-[750px]"
          aria-label="MCP Timetable Query Showcase"
        >
          <div className="relative grid min-h-[240px] grid-cols-1 pb-11">
            {cards.map((card, idx) => {
              const depth = (idx - activeIndex + cards.length) % cards.length;
              const isFront = depth === 0;
              const scale = (1 - depth * 0.045).toFixed(3);
              return (
                <div
                  key={card.id}
                  className={`fq-deck-slot ${
                    isFront ? "pointer-events-auto" : "pointer-events-none"
                  }`}
                  data-front={isFront ? "true" : "false"}
                  style={
                    {
                      "--d": depth,
                      "--s": scale,
                    } as React.CSSProperties
                  }
                >
                  <article
                    onClick={isFront ? cycleNext : undefined}
                    className={`relative flex flex-col gap-3.5 rounded-[24px] border border-[var(--fq-landing-line-strong)] bg-white p-5 text-left shadow-[0_2px_4px_rgba(6,6,6,0.04),0_24px_36px_-18px_rgba(0,74,173,0.16)] md:rounded-[30px] md:px-8 md:py-7 ${
                      isFront ? "cursor-pointer" : ""
                    }`}
                  >
                    <div className="flex flex-wrap items-center gap-3.5">
                      <div className="grid h-12 w-12 flex-none place-items-center rounded-[14px] border border-border bg-surface">
                        <img
                          src="/assets/feeliq-emblem.png"
                          alt=""
                          className="h-7 w-7 object-contain"
                          aria-hidden="true"
                        />
                      </div>
                      <div className="flex min-w-0 flex-col gap-0.5">
                        <b className="text-[16px] font-bold tracking-[-0.01em] text-ink">
                          {card.source}
                        </b>
                        <span className="truncate text-[12.5px] text-[var(--fq-landing-ink-muted)]">
                          {card.meta}
                        </span>
                      </div>
                      <span className="ml-auto inline-flex h-[30px] items-center gap-1.5 whitespace-nowrap rounded-full border border-[#ffa51f]/40 bg-accent-soft px-3 text-[12px] font-semibold text-[#9e5d00]">
                        {card.badge}
                      </span>
                    </div>

                    <div className="text-[16.5px] font-semibold leading-[1.4] tracking-[-0.015em] text-ink md:text-[18.5px]">
                      {card.title}
                    </div>
                    <p className="text-[14.5px] leading-[1.55] text-[#060606]/78">
                      {card.body}
                    </p>
                    <div className="flex flex-wrap items-center gap-1.5">
                      {card.chips.map((chip) => (
                        <span
                          key={chip}
                          className="inline-flex h-[26px] items-center gap-1.5 rounded-md border border-border bg-surface py-0.5 pl-1 pr-2.5 text-[12px] font-medium text-ink"
                        >
                          <span className="grid h-[19px] w-[19px] place-items-center rounded bg-white text-brand">
                            •
                          </span>
                          <span>{chip}</span>
                        </span>
                      ))}
                    </div>
                  </article>
                </div>
              );
            })}
          </div>

          <div className="mt-3 flex items-center justify-center gap-2">
            <Button
              variant="secondary"
              size="sm"
              className="fq-icon-btn fq-icon-btn-sm"
              onClick={cyclePrev}
              aria-label="Previous query showcase card"
            >
              <ChevronLeft size={15} aria-hidden="true" />
            </Button>
            <div
              className="flex items-center gap-1.5 px-2"
              role="tablist"
              aria-label="Select showcase card"
            >
              {cards.map((card, idx) => {
                const selected = idx === activeIndex;
                return (
                  <button
                    key={card.id}
                    type="button"
                    role="tab"
                    aria-selected={selected}
                    aria-label={`Show ${card.source}`}
                    onClick={() => setActiveIndex(idx)}
                    className={`h-2 rounded-full transition-all ${
                      selected
                        ? "w-6 bg-brand"
                        : "w-2 bg-[var(--fq-landing-line-strong)] hover:bg-brand/50"
                    }`}
                  />
                );
              })}
            </div>
            <Button
              variant="secondary"
              size="sm"
              className="fq-icon-btn fq-icon-btn-sm"
              onClick={cycleNext}
              aria-label="Next query showcase card"
            >
              <ChevronRight size={15} aria-hidden="true" />
            </Button>
          </div>
        </div>
      </div>
    </section>
  );
}
