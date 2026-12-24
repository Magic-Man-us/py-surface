import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";

export default function MarkdownText({ value }: { value: string }) {
  return (
    <div className="pysurface-markdown">
      <Markdown
        remarkPlugins={[remarkGfm]}
        skipHtml
        components={{
          input: ({ checked }) => (
            <input
              type="checkbox"
              disabled
              aria-label={checked ? "Completed task" : "Incomplete task"}
              checked={!!checked}
            />
          ),
          img: ({ alt }) => <span>{alt}</span>,
          a: ({ href, children }) =>
            href && /^(https?:\/\/|mailto:|#)/i.test(href) ? (
              <a href={href} rel="noopener noreferrer">
                {children}
              </a>
            ) : (
              <span>{children}</span>
            ),
          table: ({ children }) => (
            <div
              className="pysurface-scroll"
              role="region"
              tabIndex={0}
              aria-label="Markdown table"
            >
              <table>{children}</table>
            </div>
          ),
        }}
      >
        {value}
      </Markdown>
    </div>
  );
}
