import type { ReactNode } from "react";

// `code`, **bold** and [text](https://link). Everything becomes React text, so nothing written in the admin can run as HTML or script.
const INLINE = /(`[^`]+`|\*\*[^*]+\*\*|\[[^\]]+\]\((?:https?:\/\/|mailto:|\/)[^)\s]+\))/g;

function inline(text: string): ReactNode[] {
  return text.split(INLINE).map((part, i) => {
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) return <code key={i}>{part.slice(1, -1)}</code>;
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) return <strong key={i}>{part.slice(2, -2)}</strong>;
    const link = /^\[([^\]]+)\]\(([^)]+)\)$/.exec(part);
    return link ? <a key={i} href={link[2]} rel="noreferrer">{link[1]}</a> : part;
  });
}

/** The small text format staff write help articles in: empty line = new paragraph, # heading, - list. */
export function PlainArticle({ text }: { text: string }) {
  return (
    <>
      {text.replace(/\r/g, "").split(/\n\s*\n/).filter((b) => b.trim()).map((block, i) => {
        const lines = block.trim().split("\n");
        if (lines.every((l) => /^\s*[-*] /.test(l))) return <ul key={i}>{lines.map((l, j) => <li key={j}>{inline(l.replace(/^\s*[-*] /, ""))}</li>)}</ul>;
        if (/^#+ /.test(lines[0])) return <div key={i}><h3>{inline(lines[0].replace(/^#+ /, ""))}</h3>{lines.length > 1 && <p>{inline(lines.slice(1).join(" "))}</p>}</div>;
        return <p key={i} style={{ whiteSpace: "pre-line" }}>{inline(lines.join("\n"))}</p>;
      })}
    </>
  );
}
