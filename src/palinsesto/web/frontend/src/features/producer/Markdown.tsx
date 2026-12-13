import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";

/**
 * Renders Producer replies as GitHub-flavoured Markdown, copied from Accanto. Replies can echo
 * text from fetched pages, album notes and Spotify, so: there is no `rehype-raw`, which leaves raw
 * HTML as literal text and never turns it into elements; images never load (their alt text shows
 * instead); and `safeUrl` keeps only http, https and mailto destinations, so any other link shows
 * as plain text. A link shows its destination host and opens in a new tab without a referrer, so
 * nothing loads until the owner clicks a link they can see.
 */
export function Markdown({ text }: { text: string }) {
  return (
    <div className="md">
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={COMPONENTS} urlTransform={safeUrl}>
        {text}
      </ReactMarkdown>
    </div>
  );
}

/** The URL when it is absolute http, https or mailto; anything else becomes no URL at all. */
function safeUrl(value: string): string {
  try {
    const url = new URL(value);
    return ["http:", "https:", "mailto:"].includes(url.protocol) ? url.href : "";
  } catch {
    return "";
  }
}

// Headings show as bold lines: a reply is a chat message, not a document with an outline.
const Heading: Components["h1"] = ({ children }) => (
  <p>
    <strong>{children}</strong>
  </p>
);

const COMPONENTS: Components = {
  h1: Heading,
  h2: Heading,
  h3: Heading,
  h4: Heading,
  h5: Heading,
  h6: Heading,
  // Never loaded: a remote image could carry data out in its URL.
  img: ({ alt }) => <span className="md-image">[image{alt ? `: ${alt}` : ""}]</span>,
  a: ({ href, children }) => {
    if (!href) return <span>{children}</span>;
    const url = new URL(href);
    const destination = url.protocol === "mailto:" ? url.pathname : url.host;
    const text = typeof children === "string" ? children : null;
    return (
      <a
        href={href}
        title={href}
        target="_blank"
        rel="noopener noreferrer nofollow"
        referrerPolicy="no-referrer"
      >
        {children}
        {text !== href && text !== destination && <span className="md-host"> ({destination})</span>}
        <span aria-hidden="true"> ↗</span>
        <span className="sr-only"> (opens in a new tab)</span>
      </a>
    );
  },
  // A wide table scrolls sideways inside the reply instead of squeezing its columns.
  table: ({ children }) => (
    // biome-ignore lint/a11y/noNoninteractiveTabindex: Keyboard users scroll the table.
    <section className="md-table" aria-label="Table" tabIndex={0}>
      <table>{children}</table>
    </section>
  ),
};
