"use client";

import React, { useId, useState } from "react";

export interface TelemetryPoint {
  label: string;
  value: number;
  secondaryValue?: number;
  hint?: string;
}

export interface TelemetryChartProps {
  data: TelemetryPoint[];
  mode?: "smooth" | "area" | "bar";
  height?: number;
  primaryLabel?: string;
  secondaryLabel?: string;
  color?: string;
  secondaryColor?: string;
  emptyText?: string;
  hideLegendHeader?: boolean;
  className?: string;
}

const VIEWBOX_WIDTH = 640;

/**
 * Convert cartesian points into a smooth Catmull-Rom cubic bezier SVG path string.
 */
function buildSmoothPath(coords: Array<{ x: number; y: number }>): string {
  if (coords.length === 0) return "";
  if (coords.length === 1) return `M ${coords[0].x.toFixed(1)},${coords[0].y.toFixed(1)}`;
  const segments: string[] = [`M ${coords[0].x.toFixed(1)},${coords[0].y.toFixed(1)}`];
  for (let i = 0; i < coords.length - 1; i++) {
    const p0 = coords[i - 1] ?? coords[i];
    const p1 = coords[i];
    const p2 = coords[i + 1];
    const p3 = coords[i + 2] ?? p2;
    const cp1x = p1.x + (p2.x - p0.x) / 6;
    const cp1y = p1.y + (p2.y - p0.y) / 6;
    const cp2x = p2.x - (p3.x - p1.x) / 6;
    const cp2y = p2.y - (p3.y - p1.y) / 6;
    segments.push(
      `C ${cp1x.toFixed(1)},${cp1y.toFixed(1)} ${cp2x.toFixed(1)},${cp2y.toFixed(1)} ${p2.x.toFixed(1)},${p2.y.toFixed(1)}`
    );
  }
  return segments.join(" ");
}

/**
 * Zero-dependency responsive SVG smooth-spline, area, or bar chart for telemetry trends.
 */
export function TelemetryChart({
  data,
  mode = "area",
  height = 200,
  primaryLabel = "Requests",
  secondaryLabel = "Errors",
  color = "var(--color-brand)",
  secondaryColor = "var(--color-accent)",
  emptyText = "No telemetry data recorded yet.",
  hideLegendHeader = false,
  className = "",
}: TelemetryChartProps) {
  const gradientId = useId();
  const [activeIndex, setActiveIndex] = useState<number | null>(null);

  if (data.length === 0) {
    return (
      <div
        className={className}
        style={{
          height,
          display: "grid",
          placeItems: "center",
          color: "var(--color-ink-muted)",
          fontSize: 13,
          border: "1px dashed var(--color-border)",
          borderRadius: 12,
        }}
      >
        {emptyText}
      </div>
    );
  }

  const hasSecondary = data.some((d) => typeof d.secondaryValue === "number");
  const rawMax = Math.max(
    1,
    ...data.map((d) => Math.max(d.value, d.secondaryValue ?? 0))
  );
  const maxVal = mode === "smooth" ? Math.max(10, Math.ceil(rawMax / 5) * 5) : rawMax;

  const isSmooth = mode === "smooth";
  const padTop = isSmooth ? 28 : 14;
  const padBottom = 26;
  const padLeft = isSmooth ? 32 : 16;
  const padRight = 16;
  const plotWidth = VIEWBOX_WIDTH - padLeft - padRight;
  const plotHeight = Math.max(60, height - padTop - padBottom);

  const getX = (index: number) => {
    if (data.length === 1) return padLeft + plotWidth / 2;
    return padLeft + (index / (data.length - 1)) * plotWidth;
  };
  const getY = (val: number) =>
    padTop + plotHeight - (Math.max(0, val) / maxVal) * plotHeight;

  const primaryCoords = data.map((d, i) => ({ x: getX(i), y: getY(d.value) }));
  const secondaryCoords = hasSecondary
    ? data.map((d, i) => ({ x: getX(i), y: getY(d.secondaryValue ?? 0) }))
    : [];

  const smoothLinePath = isSmooth ? buildSmoothPath(primaryCoords) : "";
  const smoothAreaPath =
    isSmooth && data.length > 1
      ? `${smoothLinePath} L ${getX(data.length - 1).toFixed(1)},${(padTop + plotHeight).toFixed(1)} L ${getX(0).toFixed(1)},${(padTop + plotHeight).toFixed(1)} Z`
      : "";
  const smoothSecondaryPath =
    isSmooth && hasSecondary ? buildSmoothPath(secondaryCoords) : "";

  const primaryPoints = primaryCoords.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`);
  const areaPath =
    !isSmooth && data.length > 1
      ? `M ${getX(0).toFixed(1)},${(padTop + plotHeight).toFixed(1)} L ${primaryPoints.join(" L ")} L ${getX(data.length - 1).toFixed(1)},${(padTop + plotHeight).toFixed(1)} Z`
      : "";
  const secondaryPoints = secondaryCoords.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`);

  // Default highlight on smooth charts: pick the highest non-zero point so peak callout is visible.
  let peakIndex = data.length - 1;
  let peakVal = -1;
  for (let i = 0; i < data.length; i++) {
    if (data[i].value > peakVal) {
      peakVal = data[i].value;
      peakIndex = i;
    }
  }
  const highlightedIndex =
    activeIndex !== null ? activeIndex : isSmooth && peakVal > 0 ? peakIndex : null;

  const activePoint = activeIndex !== null ? data[activeIndex] : null;
  const barSlotWidth = plotWidth / data.length;
  const barWidth = Math.max(6, Math.min(28, barSlotWidth * (hasSecondary ? 0.34 : 0.56)));

  const labelStep = Math.max(1, Math.ceil(data.length / (isSmooth ? 9 : 8)));
  const gridRatios = isSmooth ? [0, 0.25, 0.5, 0.75, 1] : [0, 0.5, 1];

  return (
    <div className={`fq-chart-wrap ${className}`.trim()}>
      {!hideLegendHeader ? (
        <div className="fq-chart-meta">
          <div className="fq-chart-legend">
            <span className="fq-chart-legend-item">
              <span className="fq-chart-swatch" style={{ background: color }} />
              <span>{primaryLabel}</span>
            </span>
            {hasSecondary ? (
              <span className="fq-chart-legend-item">
                <span className="fq-chart-swatch" style={{ background: secondaryColor }} />
                <span>{secondaryLabel}</span>
              </span>
            ) : null}
          </div>
          {!isSmooth ? (
            <div className="fq-tabular" style={{ minHeight: 18 }}>
              {activePoint ? (
                <span>
                  <strong>{activePoint.label}</strong>: {activePoint.value}{" "}
                  {primaryLabel.toLowerCase()}
                  {typeof activePoint.secondaryValue === "number"
                    ? ` · ${activePoint.secondaryValue} ${secondaryLabel.toLowerCase()}`
                    : ""}
                  {activePoint.hint ? ` (${activePoint.hint})` : ""}
                </span>
              ) : (
                <span>Peak: {rawMax}</span>
              )}
            </div>
          ) : null}
        </div>
      ) : null}

      <svg
        viewBox={`0 0 ${VIEWBOX_WIDTH} ${height}`}
        style={{ width: "100%", height, display: "block", overflow: "visible" }}
        role="img"
        aria-label={`${primaryLabel} telemetry chart`}
      >
        <defs>
          <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={color} stopOpacity={isSmooth ? "0.24" : "0.22"} />
            <stop offset="100%" stopColor={color} stopOpacity="0.01" />
          </linearGradient>
        </defs>

        {gridRatios.map((ratio) => {
          const y = padTop + plotHeight * ratio;
          const tickVal = Math.round(maxVal * (1 - ratio));
          return (
            <g key={ratio}>
              {isSmooth ? (
                <text
                  x={padLeft - 8}
                  y={y + 3}
                  textAnchor="end"
                  fontSize="10"
                  fill="var(--color-ink-soft)"
                >
                  {tickVal}
                </text>
              ) : null}
              <line
                x1={padLeft}
                x2={VIEWBOX_WIDTH - padRight}
                y1={y}
                y2={y}
                stroke="var(--color-border-soft)"
                strokeDasharray="3 3"
              />
            </g>
          );
        })}

        {isSmooth ? (
          <>
            {smoothAreaPath ? (
              <path d={smoothAreaPath} fill={`url(#${gradientId})`} />
            ) : null}
            {smoothLinePath ? (
              <path
                d={smoothLinePath}
                fill="none"
                stroke={color}
                strokeWidth="2.3"
                strokeLinecap="round"
              />
            ) : null}
            {hasSecondary && smoothSecondaryPath ? (
              <path
                d={smoothSecondaryPath}
                fill="none"
                stroke={secondaryColor}
                strokeWidth="1.9"
                strokeLinecap="round"
              />
            ) : null}

            {highlightedIndex !== null ? (() => {
              const hx = getX(highlightedIndex);
              const hy = getY(data[highlightedIndex].value);
              const pillLabel = Number(data[highlightedIndex].value).toLocaleString();
              const pillWidth = Math.max(36, pillLabel.length * 8 + 16);
              const pillX = Math.max(
                padLeft,
                Math.min(VIEWBOX_WIDTH - padRight - pillWidth, hx - pillWidth / 2)
              );
              const pillY = Math.max(2, hy - 28);
              return (
                <g pointerEvents="none">
                  <line
                    x1={hx}
                    x2={hx}
                    y1={pillY + 20}
                    y2={padTop + plotHeight}
                    stroke="var(--color-ink-muted)"
                    strokeWidth="1"
                    opacity="0.45"
                  />
                  <line
                    x1={padLeft}
                    x2={VIEWBOX_WIDTH - padRight}
                    y1={hy}
                    y2={hy}
                    stroke="var(--color-border)"
                    strokeDasharray="3 3"
                  />
                  <circle
                    cx={hx}
                    cy={hy}
                    r={4.5}
                    fill={color}
                    stroke="#ffffff"
                    strokeWidth="2"
                  />
                  <rect
                    x={pillX}
                    y={pillY}
                    width={pillWidth}
                    height={20}
                    rx={6}
                    fill={color}
                  />
                  <text
                    x={pillX + pillWidth / 2}
                    y={pillY + 13.5}
                    textAnchor="middle"
                    fontSize="10.5"
                    fontWeight="600"
                    fill="#ffffff"
                  >
                    {pillLabel}
                  </text>
                </g>
              );
            })() : null}

            {data.map((d, i) => {
              const cx = getX(i);
              return (
                <rect
                  key={`hit-${d.label}-${i}`}
                  x={cx - Math.max(10, barSlotWidth / 2)}
                  y={padTop}
                  width={Math.max(20, barSlotWidth)}
                  height={plotHeight}
                  fill="transparent"
                  style={{ cursor: "pointer" }}
                  onMouseEnter={() => setActiveIndex(i)}
                  onMouseLeave={() => setActiveIndex(null)}
                />
              );
            })}
          </>
        ) : mode === "area" ? (
          <>
            {areaPath ? <path d={areaPath} fill={`url(#${gradientId})`} /> : null}
            {data.length > 1 ? (
              <polyline
                fill="none"
                stroke={color}
                strokeWidth="2.4"
                strokeLinejoin="round"
                strokeLinecap="round"
                points={primaryPoints.join(" ")}
              />
            ) : null}
            {hasSecondary && data.length > 1 ? (
              <polyline
                fill="none"
                stroke={secondaryColor}
                strokeWidth="2"
                strokeDasharray="4 3"
                strokeLinejoin="round"
                strokeLinecap="round"
                points={secondaryPoints.join(" ")}
              />
            ) : null}
            {data.map((d, i) => {
              const cx = getX(i);
              const cy = getY(d.value);
              const isActive = activeIndex === i;
              return (
                <circle
                  key={`${d.label}-${i}`}
                  cx={cx}
                  cy={cy}
                  r={isActive ? 5 : data.length === 1 ? 4.5 : 3}
                  fill={color}
                  stroke="#ffffff"
                  strokeWidth="1.5"
                  style={{ cursor: "pointer" }}
                  onMouseEnter={() => setActiveIndex(i)}
                  onMouseLeave={() => setActiveIndex(null)}
                />
              );
            })}
          </>
        ) : (
          data.map((d, i) => {
            const centerX = padLeft + barSlotWidth * (i + 0.5);
            const primaryH = Math.max(2, (Math.max(0, d.value) / maxVal) * plotHeight);
            const primaryX = hasSecondary ? centerX - barWidth - 1.5 : centerX - barWidth / 2;
            const secondaryH =
              typeof d.secondaryValue === "number"
                ? Math.max(0, (Math.max(0, d.secondaryValue) / maxVal) * plotHeight)
                : 0;
            return (
              <g
                key={`${d.label}-${i}`}
                style={{ cursor: "pointer" }}
                onMouseEnter={() => setActiveIndex(i)}
                onMouseLeave={() => setActiveIndex(null)}
              >
                <rect
                  x={primaryX}
                  y={padTop + plotHeight - primaryH}
                  width={barWidth}
                  height={primaryH}
                  rx={4}
                  fill={color}
                  opacity={activeIndex === null || activeIndex === i ? 0.92 : 0.45}
                />
                {hasSecondary && secondaryH > 0 ? (
                  <rect
                    x={centerX + 1.5}
                    y={padTop + plotHeight - secondaryH}
                    width={barWidth}
                    height={secondaryH}
                    rx={4}
                    fill={secondaryColor}
                    opacity={activeIndex === null || activeIndex === i ? 0.92 : 0.45}
                  />
                ) : null}
              </g>
            );
          })
        )}

        {data.map((d, i) => {
          if (i % labelStep !== 0 && i !== data.length - 1) return null;
          const x = mode === "bar" ? padLeft + barSlotWidth * (i + 0.5) : getX(i);
          return (
            <text
              key={`lbl-${d.label}-${i}`}
              x={x}
              y={height - 6}
              textAnchor="middle"
              fontSize="10.5"
              fill="var(--color-ink-soft)"
            >
              {d.label}
            </text>
          );
        })}
      </svg>
    </div>
  );
}
