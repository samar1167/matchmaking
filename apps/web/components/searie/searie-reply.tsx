import type { ReactNode } from "react";

function formatInline(text: string): ReactNode[] {
  const parts = text.split(/(\\[\\*]|\*+)/);
  const content: ReactNode[] = [];

  for (let index = 0; index < parts.length; index++) {
    const part = parts[index];
    // Odd positions are the delimiters or escapes captured by split().
    if (index % 2 === 0) {
      content.push(part);
      continue;
    }
    if (part.startsWith("\\")) {
      content.push(part.slice(1));
      continue;
    }
    if (part.length > 3 || !/^\S/.test(parts[index + 1])) {
      content.push(part);
      continue;
    }

    const end = parts.findIndex((candidate, position) =>
      position > index &&
      position % 2 === 1 &&
      part === candidate &&
      /\S$/.test(parts[position - 1])
    );
    if (end === -1) {
      content.push(part);
      continue;
    }

    const emphasis = formatInline(parts.slice(index + 1, end).join(""));
    if (part.length === 1) {
      content.push(<em key={index}>{emphasis}</em>);
    } else {
      content.push(<strong key={index}>{part.length === 3 ? <em>{emphasis}</em> : emphasis}</strong>);
    }
    index = end;
  }

  return content;
}

const headingPattern = /^ {0,3}(#{1,6})[ \t]+(.+)$/;
const listPattern = /^ {0,3}(\d{1,9}[.)]|[-+*])[ \t]+(.+)$/;
const headingTags = ["h3", "h4", "h5", "h6", "h6", "h6"] as const;

export function SearieReply({ content }: { content: string }) {
  const lines = content.split(/\r?\n/);
  const blocks: ReactNode[] = [];

  for (let index = 0; index < lines.length;) {
    const line = lines[index++];
    const key = index;
    if (!line.trim()) {
      continue;
    }

    const heading = line.match(headingPattern);
    if (heading) {
      const Heading = headingTags[heading[1].length - 1];
      const title = heading[2].replace(/[ \t]+#+[ \t]*$/, "").trim();
      blocks.push(<Heading className="font-semibold" key={key}>{formatInline(title)}</Heading>);
      continue;
    }

    const item = line.match(listPattern);
    if (item) {
      const ordered = /^\d/.test(item[1]);
      const items = [item[2]];
      while (index < lines.length) {
        const next = lines[index].match(listPattern);
        if (!next || /^\d/.test(next[1]) !== ordered) {
          break;
        }
        items.push(next[2]);
        index++;
      }
      const listItems = items.map((text, offset) => <li key={key + offset}>{formatInline(text)}</li>);
      blocks.push(ordered
        ? <ol className="list-decimal space-y-1 pl-6" key={key} start={Number.parseInt(item[1], 10)}>{listItems}</ol>
        : <ul className="list-disc space-y-1 pl-6" key={key}>{listItems}</ul>);
      continue;
    }

    const paragraph = [line];
    while (index < lines.length && lines[index].trim() &&
      !headingPattern.test(lines[index]) && !listPattern.test(lines[index])) {
      paragraph.push(lines[index++]);
    }
    blocks.push(<p className="whitespace-pre-line" key={key}>{formatInline(paragraph.join("\n"))}</p>);
  }

  return <div className="space-y-3 break-words text-sm leading-6">{blocks}</div>;
}
