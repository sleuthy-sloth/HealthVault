"use client";

/**
 * Markdown rendering that cannot leak to the network.
 *
 * Note/report Markdown may contain remote image URLs (e.g. pasted from a
 * research page). Rendering them would make the browser fetch them —
 * a tracking-pixel / egress hole in a "local only" UI. So:
 * - images pointing at the Hub's own /api/media are loaded with the token
 *   header via apiBlobUrl;
 * - every other image is replaced by its alt text (never fetched);
 * - links render as plain anchors with rel="noreferrer" (user-clicked
 *   navigation only; nothing loads automatically), and non-http(s)/mailto/
 *   fragment hrefs are shown as text.
 */
import { useEffect, useState } from "react";
import ReactMarkdown from "react-markdown";
import { API_BASE, apiBlobUrl } from "@/lib/api";

export function AuthImage({
  path,
  alt,
  className,
}: {
  /** Hub API path, e.g. /api/media?path=03_Media%2F2026-12%2Fx.jpg */
  path: string;
  alt: string;
  className?: string;
}) {
  const [src, setSrc] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    let objectUrl: string | null = null;
    setSrc(null);
    setFailed(false);
    apiBlobUrl(path)
      .then((url) => {
        if (cancelled) {
          URL.revokeObjectURL(url);
          return;
        }
        objectUrl = url;
        setSrc(url);
      })
      .catch(() => {
        if (!cancelled) setFailed(true);
      });
    return () => {
      cancelled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [path]);

  if (failed) {
    return (
      <span className="block rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs text-slate-500">
        Photo could not be loaded from the Hub{alt ? `: ${alt}` : ""}.
      </span>
    );
  }
  if (!src) {
    return (
      <span className="block rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs text-slate-500">
        Loading photo…
      </span>
    );
  }
  // eslint-disable-next-line @next/next/no-img-element
  return <img src={src} alt={alt} className={className} />;
}

function hubMediaPath(src: string | undefined): string | null {
  if (!src) return null;
  if (src.startsWith("/api/media")) return src;
  if (src.startsWith(`${API_BASE}/api/media`)) return src.slice(API_BASE.length);
  return null;
}

export default function SafeMarkdown({ children }: { children: string }) {
  return (
    <ReactMarkdown
      components={{
        img: ({ src, alt }) => {
          const mediaPath = hubMediaPath(typeof src === "string" ? src : undefined);
          if (mediaPath) {
            return (
              <AuthImage
                path={mediaPath}
                alt={alt || "Vault photo"}
                className="max-h-72 w-full rounded-xl border border-slate-200 object-contain"
              />
            );
          }
          return (
            <span className="text-xs italic text-slate-500">
              [external image not loaded{alt ? `: ${alt}` : ""}]
            </span>
          );
        },
        a: ({ href, children: linkChildren }) => {
          const safe =
            typeof href === "string" &&
            (/^https?:\/\//i.test(href) || href.startsWith("mailto:") || href.startsWith("#"));
          if (!safe) return <span>{linkChildren}</span>;
          return (
            <a href={href} target="_blank" rel="noreferrer noopener">
              {linkChildren}
            </a>
          );
        },
      }}
    >
      {children}
    </ReactMarkdown>
  );
}
