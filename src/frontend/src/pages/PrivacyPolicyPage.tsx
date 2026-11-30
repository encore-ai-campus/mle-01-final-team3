import type { ReactNode } from "react";
import { Link, useLocation } from "react-router-dom";
import { privacyPolicyMarkdown } from "../content/privacyPolicy";
import { Card } from "../components/ui/Card";
import { PageHeader } from "../components/layout/PageHeader";
import { withRouteContext } from "../utils/routeContext";

function renderInline(text: string): ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*)/g).map((part, index) => part.startsWith("**") && part.endsWith("**")
    ? <strong key={`${part}-${index}`}>{part.slice(2, -2)}</strong>
    : <span key={`${part}-${index}`}>{part}</span>);
}

function renderMarkdown(markdown: string): ReactNode[] {
  const nodes: ReactNode[] = [];
  let listItems: string[] = [];
  let codeLines: string[] | null = null;

  const flushList = () => {
    if (listItems.length === 0) return;
    nodes.push(<ul key={`list-${nodes.length}`}>{listItems.map((item) => <li key={item}>{renderInline(item)}</li>)}</ul>);
    listItems = [];
  };

  markdown.split(/\r?\n/).forEach((line, index) => {
    if (line.trim() === "```") {
      if (codeLines === null) {
        flushList();
        codeLines = [];
      } else {
        nodes.push(<pre key={`code-${index}`}><code>{codeLines.join("\n")}</code></pre>);
        codeLines = null;
      }
      return;
    }
    if (codeLines !== null) {
      codeLines.push(line);
      return;
    }
    if (line.startsWith("* ")) {
      listItems.push(line.slice(2));
      return;
    }
    flushList();
    if (!line.trim()) return;
    if (line === "---") {
      nodes.push(<hr key={`rule-${index}`} />);
      return;
    }
    const heading = /^(#{2,3})\s+(.+)$/.exec(line);
    if (heading) {
      const Heading = heading[1].length === 2 ? "h2" : "h3";
      nodes.push(<Heading key={`heading-${index}`}>{renderInline(heading[2])}</Heading>);
      return;
    }
    if (line.startsWith("> ")) {
      nodes.push(<blockquote key={`quote-${index}`}>{renderInline(line.slice(2))}</blockquote>);
      return;
    }
    nodes.push(<p key={`paragraph-${index}`}>{renderInline(line)}</p>);
  });

  flushList();
  return nodes;
}

export function PrivacyPolicyPage() {
  const { search } = useLocation();
  const body = privacyPolicyMarkdown.replace(/^# .+\r?\n\r?\n/, "");

  return (
    <div className="page-stack">
      <PageHeader
        eyebrow="PRIVACY"
        title="SK네트웍스 CoSafety 개인정보보호방침"
        description="서비스 이용자의 개인정보 보호를 위한 운영 방침입니다."
        actions={<Link className="button button--secondary" to={withRouteContext("/account", search)}>내 정보</Link>}
      />
      <Card>
        <article className="privacy-policy__content">{renderMarkdown(body)}</article>
      </Card>
    </div>
  );
}
