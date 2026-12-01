import ReactMarkdown from "react-markdown";
import rehypeKatex from "rehype-katex";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";

interface MarkdownReaderProps {
  markdown: string;
  paperId: string;
}

export function MarkdownReader({ markdown, paperId }: MarkdownReaderProps) {
  return (
    <article className="markdown-reader" data-testid="translated-reader">
      <ReactMarkdown
        remarkPlugins={[remarkGfm, remarkMath]}
        rehypePlugins={[rehypeKatex]}
        components={{
          a: ({ children, ...props }) => (
            <a {...props} target="_blank" rel="noreferrer">
              {children}
            </a>
          ),
          img: ({ src, alt, ...props }) => {
            const source = src ?? "";
            const resolved =
              source.startsWith("assets/")
                ? `/api/translations/${paperId}/${source}`
                : source;
            return <img {...props} src={resolved} alt={alt ?? ""} loading="lazy" />;
          },
        }}
      >
        {markdown}
      </ReactMarkdown>
    </article>
  );
}
