"use client";

import React from "react";
import Script from "next/script";

declare module "react" {
  namespace JSX {
    interface IntrinsicElements {
      "dotlottie-wc": React.DetailedHTMLProps<
        React.HTMLAttributes<HTMLElement> & {
          src: string;
          autoplay?: boolean;
          loop?: boolean;
          speed?: number;
        },
        HTMLElement
      >;
    }
  }
}

export const DOTLOTTIE_WC_SCRIPT_URL =
  "https://unpkg.com/@lottiefiles/dotlottie-wc@latest/dist/dotlottie-wc.js";

export interface LottiePlayerProps {
  src: string;
  autoplay?: boolean;
  loop?: boolean;
  speed?: number;
  className?: string;
  style?: React.CSSProperties;
  "aria-hidden"?: boolean;
  "aria-label"?: string;
}

/**
 * Client wrapper for the CDN `@lottiefiles/dotlottie-wc` web component.
 */
export function LottiePlayer({
  src,
  autoplay = true,
  loop = true,
  speed,
  className,
  style,
  "aria-hidden": ariaHidden = true,
  "aria-label": ariaLabel,
}: LottiePlayerProps) {
  return (
    <>
      <Script
        id="dotlottie-wc-cdn"
        src={DOTLOTTIE_WC_SCRIPT_URL}
        strategy="afterInteractive"
        type="module"
      />
      <dotlottie-wc
        src={src}
        autoplay={autoplay || undefined}
        loop={loop || undefined}
        speed={speed}
        className={className}
        style={{
          display: "block",
          width: "100%",
          height: "auto",
          ...style,
        }}
        aria-hidden={ariaHidden}
        aria-label={ariaLabel}
      />
    </>
  );
}
