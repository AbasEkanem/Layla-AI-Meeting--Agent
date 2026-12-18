"use client";

import { memo, useState, type ReactNode } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import rehypeHighlight from "rehype-highlight";
import rehypeKatex from "rehype-katex";
import "katex/dist/katex.min.css";

/**
 * Rendered markdown for Layla's chat answers and the close report.
 *
 * GitHub-flavoured markdown (tables, strikethrough, task lists) + math (KaTeX) +
 * syntax-highlighted fenced code with a copy button. The prose/code/katex styles
 * are global (`.md`, `.hljs`, `.md-codewrap` in globals.css) so they adapt to the
 * light/dark theme and can be reused by both surfaces.
 *
 * SECURITY: react-markdown does not render raw HTML by default (no rehype-raw),
 * so untrusted transcript/web text surfaced through Layla cannot inject markup.
 */

function nodeToText(node: ReactNode): string {
  if (node == null || typeof node === "boolean") return "";
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(nodeToText).join("");
  if (typeof node === "object" && "props" in (node as { props?: unknown })) {
    return nodeToText((node as { props?: { children?: ReactNode } }).props?.children);
  }
  return "";
}

function CodeBlock({ children }: { children?: ReactNode }) {
  const [copied, setCopied] = useState(false);
  const code = nodeToText(children).replace(/\n$/, "");

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      /* clipboard blocked — no-op */
    }
  };

  return (
    <div className="md-codewrap">
      <button
        type="button"
        className={`md-copy${copied ? " copied" : ""}`}
        onClick={copy}
        aria-label="Copy code"
      >
        {copied ? "Copied" : "Copy"}
      </button>
      <pre>{children}</pre>
    </div>
  );
}

// react-markdown passes a `node` prop to component overrides; strip it before it
// reaches the DOM. Links open in a new tab.
const COMPONENTS = {
  pre: CodeBlock,
  // eslint-disable-next-line @typescript-eslint/no-explicit-any, @typescript-eslint/no-unused-vars
  a: ({ node, ...props }: any) => (
    <a {...props} target="_blank" rel="noreferrer noopener" />
  ),
};

function MarkdownImpl({ children }: { children: string }) {
  return (
    <div className="md">
      <ReactMarkdown
        remarkPlugins={[remarkGfm, remarkMath]}
        rehypePlugins={[rehypeHighlight, rehypeKatex]}
        components={COMPONENTS}
      >
        {children}
      </ReactMarkdown>
    </div>
  );
}

export default memo(MarkdownImpl);
