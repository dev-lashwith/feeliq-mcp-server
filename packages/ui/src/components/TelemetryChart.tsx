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
  mode?: "area" | "bar";
  height?: number;
  primaryLabel?: string;
  secondaryLabel?: string;
  color?: string;
  secondaryColor?: string;
  emptyText?: string;
  className?: string;
}

const VIEWBOX_WIDTH = 640;

/**
 * Zero-dependency responsive SVG area/bar chart for 24h request and error telemetry.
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
  const maxVal = Math.max(
    1,
    ...data.map((d) => Math.max(d.value, d.secondaryValue ?? 0))
  );

  const padTop = 14;
  const padBottom = 26;
  const padX = 16;
  const plotWidth = VIEWBOX_WIDTH - padX * 2;
  const plotHeight = Math.max(60, height - padTop - padBottom);

  const getX = (index: number) => {
    if (data.length === 1) return padX + plotWidth / 2;
    return padX + (index / (data.length - 1)) * plotWidth;
  };
  const getY = (val: number) => padTop + plotHeight - (Math.max(0, val) / maxVal) * plotHeight;

  const primaryPoints = data.map((d, i) => `${getX(i).toFixed(1)},${getY(d.value).toFixed(1)}`);
  const areaPath =
    data.length > 1
      ? `M ${getX(0).toFixed(1)},${(padTop + plotHeight).toFixed(1)} L ${primaryPoints.join(" L ")} L ${getX(data.length - 1).toFixed(1)},${(padTop + plotHeight).toFixed(1)} Z`
      : "";

  const secondaryPoints = hasSecondary
    ? data.map((d, i) => `${getX(i).toFixed(1)},${getY(d.secondaryValue ?? 0).toFixed(1)}`)
    : [];

  const activePoint = activeIndex !== null ? data[activeIndex] : null;
  const barSlotWidth = plotWidth / data.length;
  const barWidth = Math.max(6, Math.min(28, barSlotWidth * (hasSecondary ? 0.34 : 0.56)));

  const labelStep = Math.max(1, Math.ceil(data.length / 8));

  return (
    <div className={`fq-chart-wrap ${className}`.trim()}>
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
        <div className="fq-tabular" style={{ minHeight: 18 }}>
          {activePoint ? (
            <span>
              <strong>{activePoint.label}</strong>: {activePoint.value} {primaryLabel.toLowerCase()}
              {typeof activePoint.secondaryValue === "number"
                ? ` · ${activePoint.secondaryValue} ${secondaryLabel.toLowerCase()}`
                : ""}
              {activePoint.hint ? ` (${activePoint.hint})` : ""}
            </span>
          ) : (
            <span>Peak: {maxVal}</span>
          )}
        </div>
      </div>

      <svg
        viewBox={`0 0 ${VIEWBOX_WIDTH} ${height}`}
        style={{ width: "100%", height, display: "block", overflow: "visible" }}
        role="img"
        aria-label={`${primaryLabel} telemetry chart`}
      >
        <defs>
          <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={color} stopOpacity="0.22" />
            <stop offset="100%" stopColor={color} stopOpacity="0.01" />
          </linearGradient>
        </defs>

        {[0, 0.5, 1].map((ratio) => {
          const y = padTop + plotHeight * ratio;
          return (
            <line
              key={ratio}
              x1={padX}
              x2={VIEWBOX_WIDTH - padX}
              y1={y}
              y2={y}
              stroke="var(--color-border-soft)"
              strokeDasharray="3 3"
            />
          );
        })}

        {mode === "area" ? (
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
            const centerX = padX + barSlotWidth * (i + 0.5);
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
          const x = mode === "bar" ? padX + barSlotWidth * (i + 0.5) : getX(i);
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
